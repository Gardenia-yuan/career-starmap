# AIDD Strict Replay 时间隔离说明

- baseline = 2022
- target = 2023
- 当前稳定 ID = `CAND_2023_D7080B349414`

2024–2026 不参与：

- Candidate Generation
- Ranking
- IDF
- Existing Role Decision

未来年份只能用于 post-discovery validation。算法模块通过 literal audit，未包含 AIDD 名称、候选 ID、企业白名单、技能白名单或 AIDD 专用阈值。

严格重放结果：rank 38，Discovery Score 0.8079，independent support 40，company support 32，nearest existing role 为算法工程师，QualityFlag 为 `SOURCE_CONCENTRATED`。

最终状态是 `HUMAN_APPROVED_NEW_POSITION_CANDIDATE`，publication status 为 `NOT_PUBLISHED`。
