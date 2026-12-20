"""
skills/finance/bank_secrets.py – Bankkopplingens nycklar (via core/nycklar.py:
macOS Nyckelringen på Macen, en skyddad fil på Linux-servern).

Nycklarna ligger aldrig i filer i projektet, i .env eller i git (se avsnittet
Bankkoppling i CLAUDE.md). Allt sparas under tjänsten "Bengan bank":

  app_id          Enable Bankings program-id (står också i .pem-filens namn)
  privat_nyckel   innehållet i .pem-filen; signerar varje anrop till Enable Banking
  session         samtycket från senaste BankID: sessions-id, giltighetstid och konton (JSON)
  lagringsnyckel  nyckeln som krypterar data/bank/transaktioner.enc

Du kan se posterna i appen Nyckelhanterare (sök på "Bengan bank").
"""

from core import nycklar

SERVICE = "Bengan bank"


def read_secret(name: str) -> str | None:
    """Läser en post. None om den inte finns."""
    return nycklar.read(SERVICE, name)


def save_secret(name: str, value: str) -> None:
    """Sparar (eller ersätter) en post."""
    nycklar.save(SERVICE, name, value)


def delete_secret(name: str) -> None:
    """Tar bort en post. Gör ingenting om den inte finns."""
    nycklar.delete(SERVICE, name)
