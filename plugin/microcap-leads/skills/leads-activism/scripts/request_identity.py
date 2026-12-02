"""Identify live SEC requests using the operator's contact address."""

import os
import re


PROJECT_USER_AGENT = "microcap-leads/1"
CONTACT_ENV = "MICROCAP_SEC_CONTACT"


def sec_user_agent() -> str:
    contact = os.environ.get(CONTACT_ENV, "").strip(" \t")
    if not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", contact):
        raise ValueError(f"Set {CONTACT_ENV} to an approved contact email before making live SEC requests.")
    return f"{PROJECT_USER_AGENT} {contact}"


if __name__ == "__main__":
    try:
        sec_user_agent()
    except ValueError as error:
        raise SystemExit(str(error)) from None
    print("SEC request contact is configured.")
