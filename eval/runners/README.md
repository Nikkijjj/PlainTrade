# eval/runners/
职责：在 replay 下把成绩单写到 results/scorecard.csv，把每一题落在哪一项写到 results/cases.csv，把模型、温度、模式和提示词 hash 写到 results/settings.json，并把待人工核对的失真表写到 results/fidelity_sheet.csv。
禁止：改业务代码；调用朴素 prompt；把 API key 写进设置文件。十项指标在全库 100 题上计算。
接口：batch.run_batch(out_dir=..., run=...) -> dict。单测注入假的 run，不调用模型。
真跑：进程里把 MODE 设为 replay 后执行 `python -m eval.runners.batch`。不改 .env。难题 E1、E3、X03、X05、X06、X46、X52、G3 会再跑 3 次，结果在 results/variance.csv。
