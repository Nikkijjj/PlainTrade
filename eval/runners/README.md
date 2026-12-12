# eval/runners/
职责：在 replay 下把成绩单写到 results/scorecard.csv，把每一题落在哪一项写到 results/cases.csv。
禁止：改业务代码；调用朴素 prompt；把边界题算进原来五项的分母。
接口：batch.run_batch(out_dir=..., run=...) -> dict。单测注入假的 run，不调用模型。
