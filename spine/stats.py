"""
Numerical building blocks, stdlib only, each checked against known values.

The evaluation path needs a handful of distributions and two estimators that
the standard library does not provide: the Student t and Gamma distributions,
penalised logistic regression, and isotonic regression. They live here, in one
place, so a correction is made once and every caller gets it.

Accuracy targets, verified in `tests/test_stats.py` against published values:

  * normal and t quantiles to 1e-9 relative;
  * regularised incomplete beta and gamma to 1e-12 absolute in the range used;
  * logistic MLE to the Newton tolerance, with the penalised Hessian's inverse
    as the covariance;
  * PAV to the exact isotonic solution (it is a finite algorithm).

None of these is novel. What matters is that each is the textbook algorithm,
named, so a reader can check it: Acklam's rational approximation refined by
Halley steps for the normal quantile; Lentz's continued fraction for the
incomplete beta (Numerical Recipes 6.4); series and continued fraction for the
incomplete gamma (NR 6.2); Newton-Raphson with step halving for the logistic
likelihood; and pool-adjacent-violators for isotonic regression (Ayer et al.
1955), which is what the CORP reliability diagram uses (Dimitriadis, Gneiting
and Jordan 2021).
"""

from __future__ import annotations

import math
from dataclasses import dataclass


class StatsError(RuntimeError):
    """A numerical routine was asked for something outside its domain."""


# ---------------------------------------------------------------------------
# normal
# ---------------------------------------------------------------------------

_SQRT2 = math.sqrt(2.0)
_SQRT2PI = math.sqrt(2.0 * math.pi)


def norm_pdf(z: float) -> float:
    return math.exp(-0.5 * z * z) / _SQRT2PI


def norm_cdf(z: float) -> float:
    return 0.5 * math.erfc(-z / _SQRT2)


def norm_sf(z: float) -> float:
    """Upper tail, computed directly so it keeps precision far out."""
    return 0.5 * math.erfc(z / _SQRT2)


def norm_ppf(p: float) -> float:
    """Inverse normal CDF: Acklam's approximation, then two Halley refinements."""
    if not 0.0 < p < 1.0:
        raise StatsError(f"quantile out of range: {p}")
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
         -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00)
    plow = 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        x = (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
            ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    elif p > 1 - plow:
        q = math.sqrt(-2 * math.log(1 - p))
        x = -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / \
             ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    else:
        q = p - 0.5
        r = q * q
        x = (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / \
            (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)
    for _ in range(2):
        # Halley step on F(x) - p, using whichever tail keeps precision.
        e = norm_cdf(x) - p if x <= 0 else (1.0 - p) - norm_sf(x)
        u = e * _SQRT2PI * math.exp(0.5 * x * x)
        x = x - u / (1 + 0.5 * x * u)
    return x


# ---------------------------------------------------------------------------
# incomplete beta and Student t
# ---------------------------------------------------------------------------

def _betacf(a: float, b: float, x: float, max_iter: int = 10000) -> float:
    """Continued fraction for the incomplete beta (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            return h
    raise StatsError("incomplete beta continued fraction did not converge")


def betainc(a: float, b: float, x: float, max_iter: int = 10000) -> float:
    """Regularised incomplete beta I_x(a, b)."""
    if a <= 0 or b <= 0:
        raise StatsError("betainc needs a, b > 0")
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x, max_iter) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x, max_iter) / b


def t_sf(t: float, df: float) -> float:
    """Upper tail P(T > t) for Student t on `df` degrees of freedom."""
    if df <= 0:
        raise StatsError("degrees of freedom must be positive")
    x = df / (df + t * t)
    tail = 0.5 * betainc(df / 2.0, 0.5, x)
    return tail if t >= 0 else 1.0 - tail


def t_cdf(t: float, df: float) -> float:
    return 1.0 - t_sf(t, df) if t >= 0 else t_sf(-t, df)


def t_ppf(p: float, df: float) -> float:
    """Student t quantile by bracketed Newton on the CDF."""
    if not 0.0 < p < 1.0:
        raise StatsError(f"quantile out of range: {p}")
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -t_ppf(1.0 - p, df)
    lo, hi = 0.0, 1.0
    while t_sf(hi, df) > 1.0 - p and hi < 1e300:
        hi *= 2.0
    x = norm_ppf(p)
    x = min(max(x, lo), hi)
    for _ in range(200):
        f = t_sf(x, df) - (1.0 - p)       # decreasing in x
        if abs(f) < 1e-15:
            break
        if f > 0:
            lo = x
        else:
            hi = x
        dens = math.exp(math.lgamma((df + 1) / 2) - math.lgamma(df / 2)
                        - 0.5 * math.log(df * math.pi)
                        - (df + 1) / 2 * math.log1p(x * x / df))
        step = x + f / dens if dens > 0 else (lo + hi) / 2
        x = step if lo < step < hi else (lo + hi) / 2
        if hi - lo < 1e-14 * max(1.0, x):
            break
    return x


# ---------------------------------------------------------------------------
# incomplete gamma and the Gamma distribution
# ---------------------------------------------------------------------------

def gammainc(a: float, x: float, max_iter: int = 100000) -> float:
    """Regularised lower incomplete gamma P(a, x)."""
    if a <= 0:
        raise StatsError("gammainc needs a > 0")
    if x <= 0:
        return 0.0
    lg = math.lgamma(a)
    if x < a + 1.0:
        term = total = 1.0 / a
        ap = a
        for _ in range(max_iter):
            ap += 1.0
            term *= x / ap
            total += term
            if abs(term) < abs(total) * 1e-16:
                return total * math.exp(-x + a * math.log(x) - lg)
        raise StatsError("incomplete gamma series did not converge")
    tiny = 1e-300
    b = x + 1.0 - a
    c = 1.0 / tiny
    d = 1.0 / b
    h = d
    for i in range(1, max_iter + 1):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = d if abs(d) > tiny else tiny
        c = b + an / c
        c = c if abs(c) > tiny else tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-16:
            return 1.0 - math.exp(-x + a * math.log(x) - lg) * h
    raise StatsError("incomplete gamma continued fraction did not converge")


def gamma_ppf(q: float, shape: float, rate: float) -> float:
    """Quantile of Gamma(shape, rate), by bisection on the log scale."""
    if not 0.0 < q < 1.0:
        raise StatsError(f"quantile out of range: {q}")
    if shape <= 0 or rate <= 0:
        raise StatsError("gamma needs shape > 0 and rate > 0")
    lo, hi = 1e-300, max(1.0, shape) * 2.0
    while gammainc(shape, hi) < q:
        hi *= 2.0
    llo, lhi = math.log(lo), math.log(hi)
    for _ in range(300):
        mid = 0.5 * (llo + lhi)
        if gammainc(shape, math.exp(mid)) < q:
            llo = mid
        else:
            lhi = mid
        if lhi - llo < 1e-13:
            break
    return math.exp(0.5 * (llo + lhi)) / rate


# ---------------------------------------------------------------------------
# logistic regression by penalised maximum likelihood
# ---------------------------------------------------------------------------

def _expit(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    z = math.exp(x)
    return z / (1.0 + z)


def _solve(m: list[list[float]], v: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting. Small dense systems only."""
    n = len(v)
    a = [row[:] + [v[i]] for i, row in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-14:
            raise StatsError("singular system: not enough variation to fit")
        a[col], a[piv] = a[piv], a[col]
        for r in range(n):
            if r != col:
                f = a[r][col] / a[col][col]
                for k in range(col, n + 1):
                    a[r][k] -= f * a[col][k]
    return [a[i][n] / a[i][i] for i in range(n)]


def _inverse(m: list[list[float]]) -> list[list[float]]:
    n = len(m)
    cols = [_solve(m, [1.0 if i == j else 0.0 for i in range(n)]) for j in range(n)]
    return [[cols[j][i] for j in range(n)] for i in range(n)]


@dataclass(frozen=True)
class LogisticFit:
    coef: tuple[float, ...]
    se: tuple[float, ...]
    cov: tuple[tuple[float, ...], ...]
    loglik: float
    iterations: int
    n: int


def logistic_fit(
    rows: list[list[float]],
    y: list[int],
    *,
    penalty: float = 0.0,
    center: list[float] | None = None,
    offset: list[float] | None = None,
    tol: float = 1e-10,
    max_iter: int = 100,
) -> LogisticFit:
    """
    Maximise  sum_i [y_i η_i − log(1 + e^{η_i})] − (κ/2)‖β − c‖²,  η = Xβ + offset.

    The penalty is centred on `center`, not on zero. For the market-conditioned
    model that centre is (a=0, b=1): with no data the fit returns the market
    price unchanged, which is the correct null for this project. A penalty
    centred on zero would pull every forecast toward 50%.

    Standard errors are from the inverse of the penalised observed information.
    With κ = 0 they are the usual Wald standard errors.
    """
    n = len(y)
    if n == 0 or len(rows) != n:
        raise StatsError("rows and outcomes must be non-empty and the same length")
    if any(v not in (0, 1) for v in y):
        raise StatsError("outcomes must be 0 or 1")
    p = len(rows[0])
    c = list(center) if center is not None else [0.0] * p
    off = list(offset) if offset is not None else [0.0] * n
    if penalty < 0:
        raise StatsError("penalty cannot be negative")
    beta = c[:] if penalty > 0 else [0.0] * p

    def objective(bv: list[float]) -> float:
        ll = 0.0
        for xi, yi, oi in zip(rows, y, off):
            eta = sum(b * x for b, x in zip(bv, xi)) + oi
            # log(1 + e^eta) computed stably
            ll += yi * eta - (eta + math.log1p(math.exp(-eta)) if eta > 0
                              else math.log1p(math.exp(eta)))
        return ll - 0.5 * penalty * sum((b - ci) ** 2 for b, ci in zip(bv, c))

    cur = objective(beta)
    it = 0
    diverged = False
    for it in range(1, max_iter + 1):
        grad = [-penalty * (b - ci) for b, ci in zip(beta, c)]
        hess = [[penalty if i == j else 0.0 for j in range(p)] for i in range(p)]
        for xi, yi, oi in zip(rows, y, off):
            mu = _expit(sum(b * x for b, x in zip(beta, xi)) + oi)
            w = mu * (1.0 - mu)
            for i in range(p):
                grad[i] += (yi - mu) * xi[i]
                for j in range(p):
                    hess[i][j] += w * xi[i] * xi[j]
        try:
            step = _solve(hess, grad)
        except StatsError:
            # A Hessian that vanishes as the coefficients run off to infinity
            # is separation, not a lack of variation: say which.
            if max(abs(b) for b in beta) > 10:
                diverged = True
                break
            raise
        t = 1.0
        while True:
            cand = [b + t * s for b, s in zip(beta, step)]
            val = objective(cand)
            if val >= cur - 1e-12 or t < 1e-8:
                break
            t *= 0.5
        moved = max(abs(a - b) for a, b in zip(cand, beta))
        beta, cur = cand, val
        if moved < tol:
            break
    else:
        raise StatsError("logistic fit did not converge; the data may be separable")
    if diverged or max(abs(b) for b in beta) > 50:
        raise StatsError("logistic fit diverging: the outcomes are (quasi-)separable")

    hess = [[penalty if i == j else 0.0 for j in range(p)] for i in range(p)]
    for xi, oi in zip(rows, off):
        mu = _expit(sum(b * x for b, x in zip(beta, xi)) + oi)
        w = mu * (1.0 - mu)
        for i in range(p):
            for j in range(p):
                hess[i][j] += w * xi[i] * xi[j]
    cov = _inverse(hess)
    return LogisticFit(tuple(beta), tuple(math.sqrt(max(0.0, cov[i][i])) for i in range(p)),
                       tuple(tuple(r) for r in cov), cur, it, n)


# ---------------------------------------------------------------------------
# isotonic regression
# ---------------------------------------------------------------------------

def pav(x: list[float], y: list[float]) -> list[float]:
    """
    Isotonic (non-decreasing in x) least-squares fit of y, by pool-adjacent-violators.

    Ties in x are pooled first, so equal forecasts always receive equal
    recalibrated values. Returns fitted values in the input order.
    """
    n = len(x)
    if n != len(y):
        raise StatsError("x and y must be the same length")
    if n == 0:
        return []
    order = sorted(range(n), key=lambda i: x[i])
    # Blocks: [sum_y, weight, members]
    blocks: list[list] = []
    i = 0
    while i < n:
        j = i
        sy, members = 0.0, []
        while j < n and x[order[j]] == x[order[i]]:
            sy += y[order[j]]
            members.append(order[j])
            j += 1
        blocks.append([sy, len(members), members])
        while len(blocks) > 1 and (blocks[-2][0] / blocks[-2][1]
                                   > blocks[-1][0] / blocks[-1][1]):
            s, w, m = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += w
            blocks[-1][2].extend(m)
        i = j
    out = [0.0] * n
    for s, w, members in blocks:
        for k in members:
            out[k] = s / w
    return out


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0 or not 0 <= k <= n:
        raise StatsError("need 0 <= k <= n and n > 0")
    ph = k / n
    den = 1 + z * z / n
    centre = (ph + z * z / (2 * n)) / den
    half = z * math.sqrt(ph * (1 - ph) / n + z * z / (4 * n * n)) / den
    return max(0.0, centre - half), min(1.0, centre + half)
