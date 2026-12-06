"""Mint an access token for a demo user.

  python -m demo2_auth_roles.issue_token alice            # viewer
  python -m demo2_auth_roles.issue_token bob              # analyst
  python -m demo2_auth_roles.issue_token carol            # admin
  python -m demo2_auth_roles.issue_token dave --role analyst --hours 1
  python -m demo2_auth_roles.issue_token bob --hours -1   # already expired: shows the 401
"""
import argparse

from demo2_auth_roles.auth import SCOPES, USERS, issue_token


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("user")
    ap.add_argument("--role", choices=sorted(SCOPES), help="defaults to the demo account's role")
    ap.add_argument("--hours", type=float, default=8)
    a = ap.parse_args()
    role = a.role or USERS.get(a.user)
    if not role:
        ap.error(f"unknown demo user {a.user!r}; pass --role ({', '.join(sorted(SCOPES))})")
    print(issue_token(a.user, role, a.hours))


if __name__ == "__main__":
    main()
