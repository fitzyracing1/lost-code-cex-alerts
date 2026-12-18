# lost-code-cex-alerts digest

Generated: 2026-12-07T00:00:00Z

> Informational only: factual observations of public GitHub repositories. Not financial or trading advice.

Alerts: 11 (CRITICAL 2, HIGH 3, MEDIUM 3, INFO 3)

## CRITICAL (2)

### DMCA_TAKEDOWN - AVAX (demo/avalanchego)

- Token: AVAX (Avalanche)
- Listed on: Coinbase, Gemini
- Repository: [demo/avalanchego](https://github.com/demo/avalanchego)
- Observed: 2026-12-06T00:00:00Z
- What happened: The public repository demo/avalanchego returns HTTP 451 (unavailable for legal reasons, e.g. a DMCA takedown). Last seen default-branch head: 6e219f03136c.
- Alert id: `18ac814e233fee57`

### REPO_DELETED - DOGE (demo/dogecoin)

- Token: DOGE (Dogecoin)
- Listed on: Kraken, Binance
- Repository: [demo/dogecoin](https://github.com/demo/dogecoin)
- Observed: 2026-12-07T00:00:00Z
- What happened: The public repository demo/dogecoin is no longer reachable (HTTP 404: deleted, renamed or made private). Last seen default-branch head: a379c3af477a.
- Alert id: `376599f13bbfeadf`

## HIGH (3)

### FORCE_PUSH_ORPHAN - SOL (demo/agave)

- Token: SOL (Solana)
- Listed on: OKX, Gemini
- Repository: [demo/agave](https://github.com/demo/agave)
- Observed: 2026-12-03T00:00:00Z
- What happened: The previous head daf4c57525bc of demo/agave on main is no longer an ancestor of the current head 45bdbd6d4be3 (compare status diverged (behind_by 3)). Commits that were on the branch before may no longer be reachable from it.
- Links: [commit](https://github.com/demo/agave/commit/45bdbd6d4be38cd2aa1156b65fd4b4cad5a3165a), [compare](https://github.com/demo/agave/compare/daf4c57525bc0c7ac08403b1c4f207ac13e212fc...45bdbd6d4be38cd2aa1156b65fd4b4cad5a3165a), [previous_commit](https://github.com/demo/agave/commit/daf4c57525bc0c7ac08403b1c4f207ac13e212fc)
- Alert id: `e81ab1f78584ebae`

### MASS_DELETION - UNI (demo/v3-core)

- Token: UNI (Uniswap)
- Listed on: Binance, OKX
- Repository: [demo/v3-core](https://github.com/demo/v3-core)
- Observed: 2026-12-05T00:00:00Z
- What happened: Between 56820fd85335 and 3e42bae77d98 on demo/v3-core, the compare diff shows 2400 deleted lines and 25 removed files (thresholds: 500 deletions or 20 removed files), across 30 changed files.
- Links: [compare](https://github.com/demo/v3-core/compare/56820fd85335fb5018796b7075519c1ce0c4af42...3e42bae77d986ac97e2e6aac47d7362759f1f734)
- Alert id: `eb468bbaec910367`

### REPO_ARCHIVED - LTC (demo/litecoin)

- Token: LTC (Litecoin)
- Listed on: Coinbase
- Repository: [demo/litecoin](https://github.com/demo/litecoin)
- Observed: 2026-12-06T00:00:00Z
- What happened: The repository demo/litecoin is now marked archived (read-only) on GitHub.
- Alert id: `4763fc82209e6053`

## MEDIUM (3)

### LARGE_DIFF - BTC (demo/bitcoin)

- Token: BTC (Bitcoin)
- Listed on: Coinbase, Kraken
- Repository: [demo/bitcoin](https://github.com/demo/bitcoin)
- Observed: 2026-12-02T00:00:00Z
- What happened: Between d60241c7a861 and 236cc98abe3b on demo/bitcoin, 60 files changed with 1500 additions and 300 deletions.
- Links: [compare](https://github.com/demo/bitcoin/compare/d60241c7a861caec24a4b251c55b3816908fdb29...236cc98abe3bdba437bf2dbd6b9dd8003e65620a)
- Alert id: `4ccef5da0cc2c20b`

### LICENSE_CHANGED - LTC (demo/litecoin)

- Token: LTC (Litecoin)
- Listed on: Coinbase
- Repository: [demo/litecoin](https://github.com/demo/litecoin)
- Observed: 2026-12-02T00:00:00Z
- What happened: The license GitHub detects for demo/litecoin changed from MIT to Apache-2.0.
- Links: [license](https://github.com/demo/litecoin/blob/master/LICENSE)
- Alert id: `a200babd25ceb28f`

### BRANCH_DELETED - LINK (demo/chainlink)

- Token: LINK (Chainlink)
- Listed on: Coinbase, Kraken
- Repository: [demo/chainlink](https://github.com/demo/chainlink)
- Observed: 2026-12-04T00:00:00Z
- What happened: Branch feature/x of demo/chainlink (head bc40cbd02e14) is no longer listed.
- Links: [branches](https://github.com/demo/chainlink/branches), [previous_commit](https://github.com/demo/chainlink/commit/bc40cbd02e14eee5e49134f9a1a2414d90718ee0)
- Alert id: `ae4f87cbf162a2bf`

## INFO (3)

### NEW_COMMITS - BTC (demo/bitcoin)

- Token: BTC (Bitcoin)
- Listed on: Coinbase, Kraken
- Repository: [demo/bitcoin](https://github.com/demo/bitcoin)
- Observed: 2026-12-02T00:00:00Z
- What happened: The default branch master of demo/bitcoin moved from d60241c7a861 to 236cc98abe3b (4 commit(s) ahead). Latest commit: refactor p2p
- Links: [commit](https://github.com/demo/bitcoin/commit/236cc98abe3bdba437bf2dbd6b9dd8003e65620a), [compare](https://github.com/demo/bitcoin/compare/d60241c7a861caec24a4b251c55b3816908fdb29...236cc98abe3bdba437bf2dbd6b9dd8003e65620a)
- Alert id: `d5385c9f924a23b9`

### RELEASE_PUBLISHED - ETH (demo/geth)

- Token: ETH (Ether)
- Listed on: Coinbase, Binance
- Repository: [demo/geth](https://github.com/demo/geth)
- Observed: 2026-12-02T00:00:00Z
- What happened: A new latest release v1.1.0 was published on demo/geth (previous latest: v1.0.0).
- Links: [release](https://github.com/demo/geth/releases/tag/v1.1.0)
- Alert id: `d0df05c66a179ca0`

### NEW_COMMITS - UNI (demo/v3-core)

- Token: UNI (Uniswap)
- Listed on: Binance, OKX
- Repository: [demo/v3-core](https://github.com/demo/v3-core)
- Observed: 2026-12-05T00:00:00Z
- What happened: The default branch main of demo/v3-core moved from 56820fd85335 to 3e42bae77d98 (1 commit(s) ahead). Latest commit: remove legacy contracts
- Links: [commit](https://github.com/demo/v3-core/commit/3e42bae77d986ac97e2e6aac47d7362759f1f734), [compare](https://github.com/demo/v3-core/compare/56820fd85335fb5018796b7075519c1ce0c4af42...3e42bae77d986ac97e2e6aac47d7362759f1f734)
- Alert id: `23e139c33ce05a03`
