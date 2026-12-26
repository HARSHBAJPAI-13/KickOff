"""One mailbox = one account.

Gmail delivers harsh@gmail.com, h.arsh@gmail.com, harsh+anything@gmail.com and
harsh@googlemail.com to the SAME inbox. Without this, one person could create
many accounts with what is really one email address.

canonical_email() turns all of those into one key, which the database keeps
unique. The address the user typed is still what we show and log in with.
"""

_GMAIL = {"gmail.com", "googlemail.com"}


def canonical_email(email: str) -> str:
    local, _, domain = email.strip().lower().partition("@")
    base = local.split("+", 1)[0]  # "name+tag" is "name" on nearly every provider
    local = base or local  # never reduce an address to nothing
    if domain in _GMAIL:
        local = local.replace(".", "")  # Gmail ignores dots
        domain = "gmail.com"
    return f"{local}@{domain}"