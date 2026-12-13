# eval/cases/
职责：golden 用例（yaml），用于回归测试 agent 行为。
禁止：放真实用户数据。
全库 100 题：`golden.yaml` 15 题、`behavior.yaml` 11 题、`extended.yaml` 74 题。十项指标都在这 100 题上计算，某一项只跳过不适用的题。另有 role：代表题 30、难题 50、失败题 20，每题有一句 reference。
接口：`golden.yaml` —— 每条第 id / input / as_of / role / reference / task / code? / expect，
      expect 是可自动校验的验收点（no_advice / no_fabricated_cause / jargon_explained /
      chart_should_skip / stance_no_view_ok）。schema 说明见 golden.yaml 头注释。
