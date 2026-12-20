"""
skills/finance/wishlist.py – Räknar ut hur länge prylar tar med en prylpott.

Vad den gör:
  Givet en prylpott (kr/mån) och en önskelista med priser eller
  månadskostnader, beräknar den hur många månader varje pryl kräver.

Två typer av prylar:
  - "engångspris"   t.ex. en cykel för 4 500 kr
  - "månadskostnad" t.ex. ett gymkort för 299 kr/mån (behandlas som att
                    man "köper" en månads medlemskap i taget; varje ny
                    månad kostar igen → löpande kostnad)

Alla beräkningar görs med Decimal.
"""

from decimal import Decimal, ROUND_CEILING


def months_to_afford(price: Decimal, monthly_pot: Decimal) -> Decimal:
    """
    Beräknar hur många månader det tar att spara ihop till ett engångspris.

    Avrundar ALLTID uppåt (ROUND_CEILING) – du kan inte köpa halva månader.

    Exempel: price=1000, pot=300 -> ceil(1000/300) = 4 månader
    """
    if monthly_pot <= 0:
        raise ValueError("Prylpotten måste vara större än noll.")
    if price <= 0:
        raise ValueError("Priset måste vara större än noll.")

    # Decimal-division ger exakt resultat; ROUND_CEILING avrundar uppåt
    months = (price / monthly_pot).to_integral_value(rounding=ROUND_CEILING)
    return months


def analyse_wishlist(
    items: list[dict],
    monthly_pot: Decimal,
) -> list[dict]:
    """
    Analyserar hela önskelistan och returnerar en ny lista med resultaten.

    Varje element i 'items' ska vara ett dict med:
      "name"   -> str,  t.ex. "Cykel"
      "type"   -> str,  "engång" eller "månad"
      "amount" -> Decimal, priset (engång) eller månadskostnaden (månad)

    Returnerar samma lista men med ett extra fält:
      "months_needed" -> Decimal, antal månader

    Logik för "månad"-typ:
      Gymkort á 299 kr/mån konkurrerar direkt med prylpotten.
      Om potten är 500 kr/mån tar det 1 månad att ha råd med den
      första månaden (299 ≤ 500). Vi räknar alltså månader per
      betalning, inte total löptid (den är oändlig).
    """
    results = []

    for item in items:
        name:   str     = item["name"]
        kind:   str     = item["type"]       # "engång" eller "månad"
        amount: Decimal = item["amount"]

        months = months_to_afford(amount, monthly_pot)

        results.append({
            "name":          name,
            "type":          kind,
            "amount":        amount,
            "months_needed": months,
        })

    return results


def format_wishlist_report(results: list[dict], monthly_pot: Decimal) -> str:
    """
    Formaterar analysresultaten till en läsbar rapport-sträng.

    Används för att skriva ut resultaten i terminalen.
    """
    lines = [
        f"{'Pryl':<25} {'Typ':<10} {'Belopp':>10}  {'Månader':>8}",
        "-" * 58,
    ]

    for r in results:
        kind_label = "engångskr" if r["type"] == "engång" else "kr/mån"
        lines.append(
            f"{r['name']:<25} {r['type']:<10} "
            f"{r['amount']:>10.2f}  {r['months_needed']:>8}"
        )

    lines.append("-" * 58)
    lines.append(f"Prylpott: {monthly_pot:.2f} kr/mån")
    return "\n".join(lines)
