# Collaboration and submission workflow

> This file replaces the starter kit's instructions, which asked teams to push branches to a central organiser
> repository. AXA's current instruction is to work in each team's own fork, as described below.

## Rules

1. **Work in the team's own fork:**
   [`AbdelaliSaadali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge`](https://github.com/AbdelaliSaadali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge).
2. **Use the branch `BRANCH_Admins7`.** The submission is reviewed on this branch of the fork.
3. **Never push to the central organiser repository**, and never open pull requests against it.
4. Push only with the team's agreement. History on `BRANCH_Admins7` is not rewritten (no force push).

## Local setup

```bash
git clone https://github.com/AbdelaliSaadali/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge.git
cd HackShield-Graduate-Hackathon-2026-Data-AI-Challenge
git switch BRANCH_Admins7
```

Then follow the installation steps in the [README](README.md#installation).

## Before every commit

- `make test` passes, including the official fixture hash check (`make verify-fixtures`).
- The official starter files under `data/` and `contracts/` are unchanged.
- No secrets, `.env` files, personal data, datasets, dataset photographs or model weights are added. The
  `.gitignore` excludes them; images are allowed only in `docs/assets/screenshots/` and
  `docs/architecture/diagrams/`.
- Third-party code keeps its attribution header and is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
- Results follow [RESULTS_EXPECTATIONS.md](RESULTS_EXPECTATIONS.md).

## Team

Admins7: Abdelali Saadali, Irfan Wahyudi.
