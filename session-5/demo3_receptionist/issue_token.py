"""Mint a token for the office server:  python -m demo3_receptionist.issue_token dana"""
import argparse

from demo3_receptionist.auth import SCOPES, USERS, issue_token

ap = argparse.ArgumentParser()
ap.add_argument("user")
ap.add_argument("--role", choices=sorted(SCOPES))
ap.add_argument("--hours", type=float, default=8)
a = ap.parse_args()
if not (a.role or USERS.get(a.user)):
    ap.error(f"unknown demo user {a.user!r}; pass --role ({', '.join(sorted(SCOPES))})")
print(issue_token(a.user, a.role, a.hours))
