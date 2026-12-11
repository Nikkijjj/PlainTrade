<!--
输入：{argdoc}
输出：JSON，符合 contracts/chart.py 的 ChartSpec
约束：explanation_status=unknown 必须 decision=skip 并给 reason
-->

决策由 `adapt/chart.py` 的规则执行，运行时不调用本提示词。
LLM 不接触任何数值；出图类型、caption 与 skip reason 都由纯函数决定。
