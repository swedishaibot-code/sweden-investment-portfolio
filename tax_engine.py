"""Swedish ISK vs AF (Aktie- och fondkonto) tax simulator using 2027 rules.
Supports initial lump-sum principal PLUS recurring monthly or quarterly contributions (定投).
"""

import pandas as pd

# 2027 Swedish standard rates (Skatteverket / Avanza):
# Statslaneranta (2026-11-30) = 2.88% -> Schablonranta = 3.88% -> Effective ISK tax = 1.164%
ISK_RATE_2027 = 0.01164
ISK_TAX_FREE_ALLOWANCE_SEK = 300_000.0
AF_ANNUAL_FUND_TAX_RATE = 0.0012  # 0.4% schablonintakt * 30%
AF_CAPITAL_GAINS_TAX_RATE = 0.30


def simulate_isk_vs_af(
    principal_sek: float,
    horizon_years: int,
    gross_cagr: float,
    weighted_fee_pct: float,
    use_isk_allowance: bool = True,
    dca_amount_sek: float = 0.0,
    dca_frequency: str = "monthly",  # "monthly" or "quarterly"
) -> dict:
    """Return year-by-year net balance trajectory and tax summary for ISK vs AF with DCA."""
    net_cagr = gross_cagr - (weighted_fee_pct / 100.0)
    monthly_rate = (1.0 + net_cagr) ** (1.0 / 12.0) - 1.0
    allowance = ISK_TAX_FREE_ALLOWANCE_SEK if use_isk_allowance else 0.0

    # Determine which months (1..12) receive a contribution
    if dca_amount_sek > 0:
        contrib_months = set(range(1, 13)) if dca_frequency == "monthly" else {3, 6, 9, 12}
    else:
        contrib_months = set()

    isk_bal = principal_sek
    af_bal = principal_sek
    pre_tax_bal = principal_sek
    total_contributed = principal_sek

    total_isk_tax = 0.0
    total_af_annual_tax = 0.0

    rows = [
        {
            "Year": 0,
            "Total_Contributed": round(total_contributed),
            "ISK_Net": round(principal_sek),
            "AF_Net_If_Sold": round(principal_sek),
            "Pre_Tax_Growth": round(principal_sek),
        }
    ]

    for y in range(1, horizon_years + 1):
        yearly_deposits = 0.0
        for m in range(1, 13):
            dep = dca_amount_sek if m in contrib_months else 0.0
            yearly_deposits += dep
            total_contributed += dep

            pre_tax_bal = (pre_tax_bal + dep) * (1.0 + monthly_rate)
            isk_bal = (isk_bal + dep) * (1.0 + monthly_rate)
            af_bal = (af_bal + dep) * (1.0 + monthly_rate)

        # ISK annual tax approximation:
        # Capital base uses balance plus deposits during the year (quarterly average rule simplified)
        isk_taxable_base = max(0.0, isk_bal + 0.25 * yearly_deposits - allowance)
        isk_tax = isk_taxable_base * ISK_RATE_2027
        total_isk_tax += isk_tax
        isk_bal -= isk_tax

        # AF annual 0.12% fund tax + exit 30% capital gains tax if liquidated at year y
        af_annual_tax = af_bal * AF_ANNUAL_FUND_TAX_RATE
        total_af_annual_tax += af_annual_tax
        af_bal -= af_annual_tax
        af_exit_gain = max(0.0, af_bal - total_contributed)
        af_exit_tax = af_exit_gain * AF_CAPITAL_GAINS_TAX_RATE
        af_net_if_sold = af_bal - af_exit_tax

        rows.append(
            {
                "Year": y,
                "Total_Contributed": round(total_contributed),
                "ISK_Net": round(isk_bal),
                "AF_Net_If_Sold": round(af_net_if_sold),
                "Pre_Tax_Growth": round(pre_tax_bal),
            }
        )

    final_af_gain = max(0.0, af_bal - total_contributed)
    final_af_exit_tax = final_af_gain * AF_CAPITAL_GAINS_TAX_RATE
    total_af_tax = total_af_annual_tax + final_af_exit_tax
    af_final_net = af_bal - final_af_exit_tax

    diff = isk_bal - af_final_net
    better = "ISK" if diff >= 0 else "AF"

    return {
        "df_trajectory": pd.DataFrame(rows),
        "total_contributed": total_contributed,
        "isk_final_net": isk_bal,
        "isk_total_tax": total_isk_tax,
        "af_final_net": af_final_net,
        "af_total_tax": total_af_tax,
        "af_annual_tax": total_af_annual_tax,
        "af_exit_tax": final_af_exit_tax,
        "better_account": better,
        "advantage_sek": abs(diff),
        "net_cagr": net_cagr,
    }
