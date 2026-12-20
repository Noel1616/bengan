"""
skills/finance/advisor.py - Högnivågränssnitt för Bengan ekonomianalys.

Köpen kommer från transactions.load_transactions(): hämtade köp från banken
och äldre köp från kontoutdraget.
"""

from skills.finance import review
from skills.finance.categorizer import categorize_all
from skills.finance.stats import monthly_summaries, average_stats
from skills.finance.income import planned_income_for_month
from skills.finance.transactions import get_latest_csv_path, load_transactions  # noqa: F401 (används av andra moduler)


def count_unknown_transactions() -> int:
    """
    Hur många utgifter som Bengan inte känner igen, med hänsyn till både
    categories.json och inlärda regler. Bara antalet – själva köpen visas
    på ekonomisidan och skickas aldrig till AI:n.
    """
    skipped, seen = review.load_state()
    return review.count_open(categorize_all(load_transactions()), skipped, seen)


def get_quick_financial_overview() -> str:
    """Ger en snabb textöversikt över genomsnittligt överskott och kostnader."""
    transactions = load_transactions()
    if not transactions:
        return "Inga köp hittades, varken hämtade från banken eller i data/bank/."

    monthly = monthly_summaries(categorize_all(transactions), planned_income_for_month)
    avg = average_stats(monthly)

    return (
        f"Genomsnittlig inkomst: {avg['snitt_inkomst']:,.0f} kr/mån. "
        f"Fasta kostnader: {avg['snitt_fast']:,.0f} kr/mån. "
        f"Rörliga kostnader: {avg['snitt_rorlig']:,.0f} kr/mån. "
        f"Månatligt överskott: {avg['snitt_overskott']:,.0f} kr/mån."
    )
