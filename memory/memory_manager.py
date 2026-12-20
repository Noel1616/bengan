"""
memory/memory_manager.py - Hanterar Noels profil, vanor och sparade regler.
"""

import json
from pathlib import Path

PROFILE_PATH = Path(__file__).parent / "profile.json"

class MemoryManager:
    def __init__(self, path: Path = PROFILE_PATH):
        self.path = path
        self.data = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {"user": {"name": "Noel", "honorific": "sir"}, "learned_rules": {"merchants": {}, "swish": {}}}
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {"user": {"name": "Noel", "honorific": "sir"}, "learned_rules": {"merchants": {}, "swish": {}}}

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)

    def learn_merchant(self, merchant_name: str, category: str):
        """Sparar en ny regel så att Jarvis minns butiken framöver."""
        if "learned_rules" not in self.data:
            self.data["learned_rules"] = {"merchants": {}, "swish": {}}
        self.data["learned_rules"]["merchants"][merchant_name.lower().strip()] = category
        self.save()

    def set_category_override(self, purchase_id: str, category: str):
        """Ändrar kategorin på ett enskilt köp (id från categorizer.purchase_ids)."""
        self.data.setdefault("category_overrides", {})[purchase_id] = category.lower().strip()
        self.data.get("trip_purchases", {}).pop(purchase_id, None)   # inte längre flyttat till en resa
        self.save()

    def add_trip(self, name: str, start: str, end: str, budget: float) -> str:
        """Lägger in en resa ("ÅÅÅÅ-MM-DD"). Returnerar resans id."""
        import secrets
        trip_id = secrets.token_hex(4)
        self.data.setdefault("trips", []).append(
            {"id": trip_id, "name": name.strip(), "start": start, "end": end, "budget": budget})
        self.data["trips"].sort(key=lambda t: t["start"])
        self.save()
        return trip_id

    def update_trip(self, trip_id: str, name: str, start: str, end: str, budget: float):
        """Ändrar namn, datum eller budget på en resa."""
        for trip in self.data.get("trips", []):
            if trip["id"] == trip_id:
                trip.update(name=name.strip(), start=start, end=end, budget=budget)
        self.data.get("trips", []).sort(key=lambda t: t["start"])
        self.save()

    def remove_trip(self, trip_id: str):
        """Tar bort en resa och köpen som flyttats till den (köpen får sin vanliga kategori igen)."""
        self.data["trips"] = [t for t in self.data.get("trips", []) if t["id"] != trip_id]
        moved = self.data.get("trip_purchases", {})
        self.data["trip_purchases"] = {pid: tid for pid, tid in moved.items() if tid != trip_id}
        self.save()

    def dismiss_trip_suggestion(self, key: str):
        """Förslag på gammal resa ("start|slut") som inte var en resa – visas aldrig igen."""
        dismissed = self.data.setdefault("trip_suggestions_dismissed", [])
        if key not in dismissed:
            dismissed.append(key)
        self.save()

    def set_trip_purchase(self, purchase_id: str, trip_id: str):
        """Flyttar ett köp (t.ex. flyget, köpt före resan) till en resa."""
        self.data.setdefault("trip_purchases", {})[purchase_id] = trip_id
        self.data.get("category_overrides", {}).pop(purchase_id, None)
        self.save()

    def set_budget(self, limits: dict):
        """Sparar månadsbudgeten: { kategori: gräns i kr } (se skills/finance/budget.py)."""
        self.data["budget"] = {k.lower().strip(): round(float(v)) for k, v in limits.items()}
        self.save()

    def choose_savings_goal(self, advice: dict, since: str, budget_limit: int | None = None):
        """
        Sparplanen: sparar ett råd som mål med gränsen som gäller nu. Om rådet
        har en budgetrad och budget_limit är lägre än den sänks raden också.
        """
        plan = self.data.setdefault("savings_plan", {"chosen": {}, "hidden": []})
        goal = advice.get("goal") or {}
        plan.setdefault("chosen", {})[advice["id"]] = {
            "title": advice["title"], "measure": goal.get("measure"), "limit": goal.get("limit"),
            "saving": advice.get("saving", 0), "since": since,
        }
        if advice["id"] in plan.get("hidden", []):
            plan["hidden"].remove(advice["id"])
        budget = self.data.get("budget")
        if budget_limit is not None and budget and advice.get("category") in budget:
            budget[advice["category"]] = min(budget[advice["category"]], budget_limit)
        self.save()

    def drop_savings_goal(self, advice_id: str):
        """Sparplanen: slutar följa ett mål (budgeten ändras inte tillbaka)."""
        self.data.get("savings_plan", {}).get("chosen", {}).pop(advice_id, None)
        self.save()

    def hide_savings_advice(self, advice_id: str, hidden: bool = True):
        """Sparplanen: "Inte för mig" döljer ett råd; hidden=False tar tillbaka det."""
        plan = self.data.setdefault("savings_plan", {"chosen": {}, "hidden": []})
        hidden_list = plan.setdefault("hidden", [])
        if hidden and advice_id not in hidden_list:
            hidden_list.append(advice_id)
        if not hidden and advice_id in hidden_list:
            hidden_list.remove(advice_id)
        self.save()

    def skip_merchant(self, merchant_name: str):
        """Genomgången: döljer en okänd butik utan att spara någon regel."""
        skipped = self.data.setdefault("review", {}).setdefault("skipped", [])
        name = merchant_name.lower().strip()
        if name not in skipped:
            skipped.append(name)
        self.save()

    def skip_purchase(self, purchase_id: str):
        """Stora okända köp: döljer ett enskilt köp för gott."""
        skipped = self.data.setdefault("review", {}).setdefault("skipped_purchases", [])
        if purchase_id not in skipped:
            skipped.append(purchase_id)
        self.save()

    def set_review_seen(self, day: str):
        """Genomgången: köp efter den här dagen ("ÅÅÅÅ-MM-DD") märks som nya."""
        self.data.setdefault("review", {})["seen"] = day
        self.save()

    def learn_swish(self, recipient: str, category: str):
        """Sparar en ny Swish-regel."""
        if "learned_rules" not in self.data:
            self.data["learned_rules"] = {"merchants": {}, "swish": {}}
        self.data["learned_rules"]["swish"][recipient.lower().strip()] = category
        self.save()

    def set_swish_contact(self, number: str, name: str, category: str = ""):
        """
        Sparar namn och valfri egen kategori för ett Swish-nummer.
        Tom kategori betyder standard ("swish & delat").
        """
        contacts = self.data.setdefault("swish_contacts", {})
        contacts[number.replace(" ", "")] = {"name": name.strip(), "category": category.lower().strip()}
        self.save()

    def set_manual_balance(self, account: str, amount: float, date: str):
        """Sparar saldot för ett konto som inte syns i kontoutdraget, t.ex. CSN-kontot eller Avanza."""
        balances = self.data.setdefault("manual_balances", {})
        balances[account.strip()] = {"amount": amount, "date": date}
        self.save()

    def add_planned_expense(self, month: str, name: str, amount: float):
        """Lägger till en planerad utgift, t.ex. en resa, för en månad ("2027-03")."""
        self.data.setdefault("planned_expenses", []).append(
            {"month": month, "name": name.strip(), "amount": amount}
        )
        self.data["planned_expenses"].sort(key=lambda e: e["month"])
        self.save()

    def remove_planned_expense(self, index: int):
        """Tar bort en planerad utgift (index i listan)."""
        expenses = self.data.get("planned_expenses", [])
        if 0 <= index < len(expenses):
            expenses.pop(index)
            self.save()

    def get_context_prompt(self) -> str:
        """Genererar en kort text sammanfattning av Noels profil för LLM:en."""
        goals = self.data.get("financial_goals", {})
        target = goals.get("monthly_savings_target", 5000)
        rules_count = len(self.data.get("learned_rules", {}).get("merchants", {}))
        
        return (
            f"Användarprofil: Noel (tilltal: sir). Månadssparmål: {target} kr. "
            f"Inlärda handlarregler: {rules_count} st."
        )
