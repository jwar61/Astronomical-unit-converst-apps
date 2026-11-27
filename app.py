"""
SMBH Mass & Velocity Dispersion Toolkit  (Streamlit)
Based on the M-sigma relation of Tremaine et al. (2002).

Run locally:
    pip install -r requirements.txt
    streamlit run app.py
"""
import io
import numpy as np
import pandas as pd
import streamlit as st
import altair as alt
from scipy.optimize import least_squares

C_KMS = 299792.458
G_PC = 4.30091e-3          # pc (km/s)^2 / Msun
LN10 = np.log(10)

st.set_page_config(page_title="SMBH Mass Toolkit", page_icon="🌌", layout="wide")
st.title("🌌 Velocity Dispersion & Black Hole Mass Toolkit")
st.caption("M•–σ relation (Tremaine et al. 2002) · spectral fitting · aperture correction · environment")

trapz = getattr(np, "trapezoid", None) or np.trapz

# ---------------------------------------------------------------- helpers
CALIBRATIONS = {
    "Tremaine et al. 2002": dict(a=8.13, da=0.06, b=4.02, db=0.32, s0=200.0, eps=0.30),
    "Gebhardt et al. 2000": dict(a=8.08, da=0.07, b=3.75, db=0.30, s0=200.0, eps=0.30),
    "Ferrarese & Merritt 2000": dict(a=8.22, da=0.06, b=4.80, db=0.54, s0=200.0, eps=0.30),
    "Kormendy & Ho 2013": dict(a=8.49, da=0.05, b=4.38, db=0.29, s0=200.0, eps=0.29),
    "Custom": dict(a=8.13, da=0.06, b=4.02, db=0.32, s0=200.0, eps=0.30),
}


def msigma(sigma, dsigma, a, da, b, db, s0, eps=0.0):
    x = np.log10(sigma / s0)
    logm = a + b * x
    var = da**2 + (x * db) ** 2 + (b * dsigma / (sigma * LN10)) ** 2 + eps**2
    return logm, np.sqrt(var)


def read_spectrum(file):
    raw = file.getvalue().decode("utf-8", errors="ignore")
    df = pd.read_csv(io.StringIO(raw), sep=None, engine="python", comment="#", header=None)
    df = df.apply(pd.to_numeric, errors="coerce").dropna(how="any")
    df = df.iloc[:, :2]
    df.columns = ["wave", "flux"]
    return df.sort_values("wave").reset_index(drop=True)


def parse_ranges(text):
    out = []
    for chunk in text.replace(";", ",").split(","):
        chunk = chunk.strip()
        if "-" in chunk:
            try:
                lo, hi = [float(v) for v in chunk.split("-")]
                out.append((lo, hi))
            except ValueError:
                pass
    return out


def legendre(n, x):
    return [np.polynomial.legendre.Legendre.basis(k)(x) for k in range(n + 1)]


def fit_sigma(wave, flux, twave, tflux, z, lam_lo, lam_hi, deg, masks,
              sig_diff=0.0, sig0=150.0):
    """Template-convolution fit (pPXF-like): G = [T * Gauss(V, sigma)] x poly."""
    wr = wave / (1 + z)
    sel = (wr >= lam_lo) & (wr <= lam_hi)
    if sel.sum() < 30:
        raise ValueError("Too few pixels in the fitting window.")
    # common log-lambda grid
    n = int(sel.sum())
    loglam = np.linspace(np.log(lam_lo), np.log(lam_hi), n)
    dln = loglam[1] - loglam[0]
    velscale = C_KMS * dln
    g = np.interp(loglam, np.log(wr), flux)
    g = g / np.nanmedian(g)
    t_log = np.log(twave)
    tf = tflux / np.nanmedian(tflux)

    wts = np.ones(n)
    lam = np.exp(loglam)
    for lo, hi in masks:
        wts[(lam >= lo) & (lam <= hi)] = 0.0
    x = np.linspace(-1, 1, n)
    P = np.array(legendre(deg, x)).T

    def model(p):
        V, sig = p
        t = np.interp(loglam - V / C_KMS, t_log, tf)      # velocity shift
        sp = max(sig, 1.0) / velscale
        m = int(np.ceil(5 * sp)) + 1
        k = np.exp(-0.5 * (np.arange(-m, m + 1) / sp) ** 2)
        k /= k.sum()
        tc = np.convolve(np.pad(t, m, mode="edge"), k, mode="valid")
        # multiplicative polynomial via linear least squares on basis T*P_k
        A = P * tc[:, None]
        coef, *_ = np.linalg.lstsq(A * wts[:, None], g * wts, rcond=None)
        return A @ coef

    def resid(p):
        return (g - model(p)) * wts

    r = least_squares(resid, x0=[0.0, sig0], bounds=([-3000, 5], [3000, 800]),
                      x_scale=[100, 50])
    dof = max(int(wts.sum()) - 2 - (deg + 1), 1)
    chi2 = float(np.sum(r.fun**2)) / dof
    try:
        cov = np.linalg.inv(r.jac.T @ r.jac) * chi2
        err = np.sqrt(np.diag(cov))
    except np.linalg.LinAlgError:
        err = np.array([np.nan, np.nan])
    V, sig = r.x
    sig_corr = np.sqrt(max(sig**2 - sig_diff**2, 0.0))
    return dict(V=V, sig=sig, dV=err[0], dsig=err[1], sig_corr=sig_corr,
                lam=lam, g=g, m=model(r.x), wts=wts, chi2=chi2, velscale=velscale)


def demo_spectra(sig_true=220.0, v_true=1500.0, z=0.05, snr=60, seed=1):
    rng = np.random.default_rng(seed)
    lines = [(4227.9, 3.0, .25), (4304.4, 5, .25), (4383.5, 3, .25), (4668, 4, .12),
             (4861.3, 4, .22), (5167.3, 2.5, .35), (5172.7, 2.5, .40), (5183.6, 2.5, .45),
             (5269, 3, .28), (5328, 3, .25), (5405, 3, .12)]
    w = np.exp(np.arange(np.log(3800), np.log(6200), 8e-5))      # rest frame
    f = np.ones_like(w) * (1 + 0.15 * (w - 4000) / 2000)
    for l, s, d in lines:
        f -= d * np.exp(-0.5 * ((w - l) / s) ** 2)
    # template: tiny broadening
    tmpl = f + rng.normal(0, 0.003, w.size)
    # galaxy: broaden + shift + redshift
    vs = C_KMS * 8e-5
    sp = sig_true / vs
    m = int(5 * sp) + 1
    k = np.exp(-0.5 * (np.arange(-m, m + 1) / sp) ** 2); k /= k.sum()
    gal = np.convolve(np.pad(f, m, mode="edge"), k, mode="valid")
    gal = np.interp(np.log(w) - v_true / C_KMS, np.log(w), gal)
    gal += rng.normal(0, 1 / snr, w.size)
    wobs = w * (1 + z)
    return (pd.DataFrame(dict(wave=wobs, flux=gal)),
            pd.DataFrame(dict(wave=w, flux=tmpl)))


if "sigma_result" not in st.session_state:
    st.session_state.sigma_result = (200.0, 10.0)

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "① Fit σ from spectrum", "② Aperture correction", "③ M• from σ",
    "④ Environment", "⑤ Parameter checklist"])

# =================================================================== TAB 1
with tab1:
    st.subheader("Measure σ by fitting the broadened template to the galaxy spectrum")
    st.markdown("Model: **G(λ) = [T(λ) ∗ f(v)] × P(λ)**, with *f(v)* a Gaussian LOSVD "
                "(mean velocity V, dispersion σ) and *P* a Legendre polynomial continuum.")
    method = st.radio("Method", ["Template fitting (pPXF-like)", "Single absorption-line Gaussian"],
                      horizontal=True)

    if method.startswith("Template"):
        c1, c2 = st.columns(2)
        with c1:
            use_demo = st.checkbox("Use synthetic demo spectra (true σ = 220 km/s, V = 1500 km/s)", True)
            gfile = tfile = None
            if not use_demo:
                gfile = st.file_uploader("Galaxy spectrum (2 columns: wavelength Å, flux)", type=["csv", "txt", "dat"])
                tfile = st.file_uploader("Template star spectrum (2 columns)", type=["csv", "txt", "dat"])
            z = st.number_input("Redshift z", 0.0, 5.0, 0.05, 0.001, format="%.4f")
        with c2:
            lo, hi = st.slider("Fit window, rest-frame Å", 3500, 9500, (4800, 5500), 10)
            deg = st.slider("Continuum polynomial degree", 0, 8, 3)
            masks_txt = st.text_input("Mask regions (rest-frame Å, e.g. 4855-4870, 4950-5010)",
                                      "4855-4870")
            sig_gal = st.number_input("Galaxy instrumental σ_inst (km/s)", 0.0, 500.0, 0.0)
            sig_tmp = st.number_input("Template instrumental σ_inst (km/s)", 0.0, 500.0, 0.0,
                                      help="If template and galaxy were observed with the same setup, "
                                           "the instrumental broadening cancels – leave both at 0.")
        if st.button("Run fit", type="primary"):
            try:
                if use_demo:
                    gdf, tdf = demo_spectra(z=z if z else 0.05)
                    z_use = z if z else 0.05
                else:
                    if gfile is None or tfile is None:
                        st.warning("Upload both spectra, or tick the demo box."); st.stop()
                    gdf, tdf = read_spectrum(gfile), read_spectrum(tfile)
                    z_use = z
                sd = np.sqrt(max(sig_gal**2 - sig_tmp**2, 0))
                res = fit_sigma(gdf.wave.values, gdf.flux.values, tdf.wave.values, tdf.flux.values,
                                z_use, lo, hi, deg, parse_ranges(masks_txt), sig_diff=sd)
                st.session_state.fit = res
                st.session_state.sigma_result = (res["sig_corr"], max(res["dsig"], 1.0)
                                                 if np.isfinite(res["dsig"]) else 10.0)
            except Exception as e:
                st.error(f"Fit failed: {e}")
        res = st.session_state.get("fit")
        if res:
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("sigma", f"{res['sig_corr']:.1f} ± {res['dsig']:.1f}")
            m2.metric("V (km/s)", f"{res['V']:.1f} ± {res['dV']:.1f}")
            m3.metric("Residual variance", f"{res['chi2']:.2e}")
            m4.metric("Pixel scale (km/s)", f"{res['velscale']:.1f}")
            df = pd.DataFrame({"wavelength": res["lam"], "galaxy": res["g"],
                               "best fit": res["m"], "residual": res["g"] - res["m"]})
            long = df.melt("wavelength", ["galaxy", "best fit"], var_name="curve", value_name="flux")
            top = alt.Chart(long).mark_line().encode(
                x=alt.X("wavelength:Q", scale=alt.Scale(zero=False)),
                y=alt.Y("flux:Q", scale=alt.Scale(zero=False), title="normalized flux"),
                color=alt.Color("curve:N", scale=alt.Scale(range=["black", "red"])),
            ).properties(width="container", height=280)
            bot = alt.Chart(df).mark_line(color="green").encode(
                x=alt.X("wavelength:Q", scale=alt.Scale(zero=False)),
                y=alt.Y("residual:Q", scale=alt.Scale(domain=[-0.15, 0.15]))
            ).properties(width="container", height=100)
            try:
                st.altair_chart(alt.vconcat(top, bot), theme=None)
            except Exception:
                st.line_chart(df.set_index("wavelength")[["galaxy", "best fit"]])
            if (res["wts"] == 0).any():
                st.caption("Masked regions are excluded from the fit.")
            st.success("σ sent to tab ③ (M• from σ).")
    else:
        st.markdown("Quick estimate from one line: σ_v = c · σ_λ / λ, then subtract the instrument in quadrature.")
        c1, c2, c3 = st.columns(3)
        lam0 = c1.number_input("Rest wavelength λ₀ (Å)", 3000.0, 10000.0, 5175.0)
        fwhm = c2.number_input("Observed line FWHM (Å, observed frame)", 0.1, 100.0, 4.0)
        zz = c3.number_input("z", 0.0, 5.0, 0.0, 0.001, format="%.4f")
        fwhm_inst = st.number_input("Instrumental FWHM (Å, observed frame)", 0.0, 50.0, 2.0)
        s_obs = C_KMS * (fwhm / 2.3548) / (lam0 * (1 + zz))
        s_inst = C_KMS * (fwhm_inst / 2.3548) / (lam0 * (1 + zz))
        s_int = np.sqrt(max(s_obs**2 - s_inst**2, 0))
        a, b, c = st.columns(3)
        a.metric("σ_obs (km/s)", f"{s_obs:.1f}")
        b.metric("σ_inst (km/s)", f"{s_inst:.1f}")
        c.metric("σ_intrinsic (km/s)", f"{s_int:.1f}")
        ds = st.number_input("Uncertainty on σ (km/s)", 0.0, 100.0, 10.0)
        if st.button("Send σ to tab ③"):
            st.session_state.sigma_result = (s_int, ds)
            st.success("Sent.")

# =================================================================== TAB 2
with tab2:
    st.subheader("Luminosity-weighted σ within a metric aperture (Tremaine et al. 2002)")
    st.markdown("σ² = ∫(σ(r)² + V(r)²) I(r) r dr / ∫ I(r) r dr, evaluated out to R "
                "(e.g. R = r_e or r_e/8). Edit the radial profile below.")
    default = pd.DataFrame(dict(r_arcsec=[0.1, 0.3, 0.6, 1.0, 2.0, 4.0, 8.0],
                                sigma=[260, 245, 235, 225, 215, 205, 195],
                                V_rot=[0, 5, 10, 20, 40, 60, 80],
                                I_rel=[100, 40, 18, 8, 2.5, 0.6, 0.12]))
    prof = st.data_editor(default, num_rows="dynamic")
    re_ = st.number_input("Effective radius r_e (arcsec)", 0.1, 100.0, 5.0)
    prof = prof.dropna().sort_values("r_arcsec")
    r = prof.r_arcsec.values

    def sig_ap(R):
        rr = np.linspace(0, R, 800)
        s = np.interp(rr, r, prof.sigma.values)
        v = np.interp(rr, r, prof.V_rot.values)
        I = np.interp(rr, r, prof.I_rel.values)
        w = I * rr
        return np.sqrt(trapz((s**2 + v**2) * w, rr) / trapz(w, rr))

    if len(prof) >= 2:
        out = pd.DataFrame({"Aperture": ["r_e/8", "r_e/2", "r_e"],
                            "R (arcsec)": [re_ / 8, re_ / 2, re_]})
        out["σ_ap (km/s)"] = [sig_ap(R) for R in out["R (arcsec)"]]
        st.dataframe(out, hide_index=True)
        if st.button("Use σ(r_e) in tab ③"):
            st.session_state.sigma_result = (float(out["σ_ap (km/s)"].iloc[2]), 10.0)
            st.success("Sent.")
    st.info("Avoid the empirical σ_c → σ_{r_e/8} power-law extrapolation: Tremaine et al. warn it adds "
            "systematic error. Use σ measured directly in a defined metric aperture.")

# =================================================================== TAB 3
with tab3:
    st.subheader("Black hole mass from the M•–σ relation")
    st.latex(r"\log_{10}\!\left(\frac{M_\bullet}{M_\odot}\right)=\alpha+\beta\log_{10}\!\left(\frac{\sigma}{\sigma_0}\right)")
    cal = st.selectbox("Calibration", list(CALIBRATIONS))
    p = CALIBRATIONS[cal]
    editable = cal == "Custom"
    c1, c2, c3, c4, c5, c6 = st.columns(6)
    a = c1.number_input("α", value=p["a"], disabled=not editable, format="%.3f")
    da = c2.number_input("δα", value=p["da"], disabled=not editable, format="%.3f")
    b = c3.number_input("β", value=p["b"], disabled=not editable, format="%.3f")
    db = c4.number_input("δβ", value=p["db"], disabled=not editable, format="%.3f")
    s0 = c5.number_input("σ₀ (km/s)", value=p["s0"], disabled=not editable)
    eps = c6.number_input("Intrinsic scatter (dex)", value=p["eps"], format="%.2f")
    s_def, ds_def = st.session_state.sigma_result
    c1, c2 = st.columns(2)
    sigma = c1.number_input("sigma", 10.0, 600.0, float(np.clip(round(s_def, 1), 10.0, 600.0)))
    dsig = c2.number_input("δσ (km/s)", 0.0, 100.0, float(np.clip(round(ds_def, 1), 0.0, 100.0)))
    inc_eps = st.checkbox("Include intrinsic scatter in the uncertainty", True)
    logm, dlogm = msigma(sigma, dsig, a, da, b, db, s0, eps if inc_eps else 0.0)
    M = 10**logm

    m1, m2, m3 = st.columns(3)
    m1.metric("log M• (M☉)", f"{logm:.2f} ± {dlogm:.2f}")
    m2.metric("M• (M☉)", f"{M:.3e}")
    m3.metric("Range (1σ)", f"{10**(logm-dlogm):.2e} – {10**(logm+dlogm):.2e}")

    st.markdown("#### Derived quantities")
    d1, d2 = st.columns(2)
    D = d1.number_input("Distance D (Mpc) for angular scale (0 = skip)", 0.0, 5000.0, 0.0)
    rh = G_PC * M / sigma**2
    rs_km = 2.953 * M
    LEdd = 1.26e38 * M
    q = pd.DataFrame({
        "Quantity": ["Sphere of influence r_h = GM•/σ²", "Schwarzschild radius r_s = 2GM•/c²",
                     "Eddington luminosity L_Edd"],
        "Value": [f"{rh:.2f} pc" + (f"  ({rh/(D*1e6)*206265:.3f} arcsec)" if D > 0 else ""),
                  f"{rs_km:.3e} km  ({rs_km/1.496e8:.2f} AU)", f"{LEdd:.3e} erg/s"]})
    st.dataframe(q, hide_index=True)

    xs = np.linspace(50, 450, 100)
    rows = [{"sigma": x, "logM": pp["a"] + pp["b"] * np.log10(x / pp["s0"]), "calibration": name}
            for name, pp in CALIBRATIONS.items() if name != "Custom" for x in xs]
    lines = alt.Chart(pd.DataFrame(rows)).mark_line().encode(
        x=alt.X("sigma:Q", scale=alt.Scale(type="log", domain=[50, 450]), title="sigma (km/s)"),
        y=alt.Y("logM:Q", scale=alt.Scale(zero=False), title="log M (Msun)"),
        color="calibration:N")
    pt = pd.DataFrame({"sigma": [sigma], "logM": [logm], "lo": [logm - dlogm], "hi": [logm + dlogm]})
    point = alt.Chart(pt).mark_point(color="black", filled=True, size=90).encode(x="sigma:Q", y="logM:Q")
    err = alt.Chart(pt).mark_rule(color="black").encode(x="sigma:Q", y="lo:Q", y2="hi:Q")
    try:
        st.altair_chart((lines + err + point).properties(width="container", height=320), theme=None)
    except Exception:
        st.line_chart(pd.DataFrame(rows).pivot(index="sigma", columns="calibration", values="logM"))
    st.caption("Alternative calibration coefficients are quoted from memory of the literature – "
               "verify against the original papers before publishing.")

# =================================================================== TAB 4
with tab4:
    st.subheader("Radio-galaxy environment")
    st.markdown("**Cluster mass from optical richness** (relation from your notes): "
                "log M₂₀₀ = (−1.49 ± 0.05) + (1.17 ± 0.03) log R_L*")
    R = st.number_input("Richness R_L*", 0.1, 5000.0, 30.0)
    lm = -1.49 + 1.17 * np.log10(R)
    dlm = np.sqrt(0.05**2 + (0.03 * np.log10(R)) ** 2)
    st.metric("log M₂₀₀", f"{lm:.2f} ± {dlm:.2f}")
    st.caption("Check the mass units used in the source paper (commonly 10¹⁴ M☉) before using this.")
    st.markdown("#### Quick environment checklist")
    chk = {
        "Optical overdensity within 0.5–1 Mpc and Δz slice (SDSS/Pan-STARRS/DESI)": st.checkbox("Overdensity found"),
        "Listed in a cluster catalogue (MaxBCG, GMBCG, WHL, FoF)": st.checkbox("In catalogue"),
        "Host is the BCG / cD galaxy": st.checkbox("Host is BCG"),
        "Diffuse thermal X-ray emission (T_X ~ 1–10 keV)": st.checkbox("Extended X-ray"),
        "Bent / WAT radio morphology": st.checkbox("Bent jets"),
        "Pressure-confined fossil lobes": st.checkbox("Confined lobes"),
    }
    score = sum(chk.values())
    verdict = ("Likely rich cluster" if score >= 4 else "Group / poor cluster" if score >= 2
               else "Probably field")
    st.metric("Evidence score", f"{score}/6", verdict)

# =================================================================== TAB 5
with tab5:
    st.subheader("What you need to measure σ")
    st.dataframe(pd.DataFrame({
        "Absorption feature": ["Ca II H & K", "G-band", "Mg I b triplet", "Na I D", "Ca II triplet"],
        "Rest λ (Å)": ["3934, 3968", "4304", "5167, 5173, 5184", "5890, 5896", "8498, 8542, 8662"],
        "Notes": ["UV/blue, strong but often saturated", "CH + metals blend",
                  "Most widely used for early-type bulges", "Can have ISM contamination",
                  "Best for dusty or higher-z sources"]}), hide_index=True)
    st.markdown("""
- **S/N** ≳ 30–100 per pixel
- **Template stars** (K/M giants), same spectrograph setup
- **Instrumental resolution** σ_inst known; σ_int = √(σ_obs² − σ_inst²)
- **Metric aperture**: long slit/IFU out to r_e (or fixed r_e/8), luminosity-weighted
- **Mask emission lines** ([O II], [O III], Hα, Hβ)
- **Redshift** z for rest-frame wavelengths
- **Distance** for converting r_h to arcsec
- Beware: inside r_h the black hole itself can raise σ by >15 %
""")
