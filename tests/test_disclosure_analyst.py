"""公告分析师单元测试。"""
from __future__ import annotations

import pytest

from agents.analysts.disclosure import DisclosureAnalyst
from contracts.argdoc import Claim


class TestDisclosureAnalyst:
    """公告分析师测试套件。"""

    def test_build_vars_empty_docs(self):
        """测试空公告列表不抛异常。"""
        analyst = DisclosureAnalyst()
        ctx = {"docs": [], "as_of": "2025-01-04", "code": "600519", "financials": {}}
        vars_dict = analyst.build_vars(ctx)

        assert "docs" in vars_dict
        assert "[]" in vars_dict["docs"]  # 空数组的JSON表示
        assert "as_of" in vars_dict
        assert vars_dict["as_of"] == "2025-01-04"

    def test_build_vars_formats_docs(self):
        """测试公告列表格式化。"""
        analyst = DisclosureAnalyst()
        ctx = {
            "docs": [
                {
                    "art_code": "AN001",
                    "title": "测试公告",
                    "notice_date": "2024-01-01",
                    "content": "",
                    "content_len": 0
                }
            ],
            "as_of": "2025-01-04",
            "code": "600519",
            "financials": {}
        }
        vars_dict = analyst.build_vars(ctx)

        assert "docs" in vars_dict
        assert "AN001" in vars_dict["docs"]
        assert "测试公告" in vars_dict["docs"]
        assert "[正文待补充]" in vars_dict["docs"]

    def test_build_vars_truncates_long_content(self):
        """测试长公告正文被截断。"""
        analyst = DisclosureAnalyst()
        long_content = "A" * 1000
        ctx = {
            "docs": [
                {
                    "art_code": "AN002",
                    "title": "长公告",
                    "notice_date": "2024-01-01",
                    "content": long_content,
                    "content_len": 1000
                }
            ],
            "as_of": "2025-01-04",
            "code": "600519",
            "financials": {}
        }
        vars_dict = analyst.build_vars(ctx)

        # 应该被截断到500字符
        import json
        docs_list = json.loads(vars_dict["docs"])
        assert len(docs_list[0]["content"]) == 500

    def test_build_vars_limits_to_10_docs(self):
        """测试最多处理10条公告。"""
        analyst = DisclosureAnalyst()
        docs = [{"art_code": f"AN{i:03d}", "title": f"公告{i}",
                 "notice_date": "2024-01-01", "content": "", "content_len": 0}
                for i in range(15)]
        ctx = {"docs": docs, "as_of": "2025-01-04", "code": "600519", "financials": {}}
        vars_dict = analyst.build_vars(ctx)

        import json
        docs_list = json.loads(vars_dict["docs"])
        assert len(docs_list) == 10  # 应该限制在10条

    def test_parse_filters_inference(self):
        """测试parse()只保留fact类型的claims。"""
        analyst = DisclosureAnalyst()

        # 创建包含fact和inference的payload
        from agents.analysts.disclosure import _Payload
        payload = _Payload(claims=[
            Claim(id="c1", type="fact", text="这是事实", evidence=["AN001"]),
            Claim(id="c2", type="inference", text="这是推断", evidence=["AN001"]),
            Claim(id="c3", type="fact", text="另一个事实", evidence=["AN002"])
        ])

        ctx = {"evidence_ids": ["AN001", "AN002"]}
        result = analyst.parse(payload, ctx)

        # 应该只返回2个fact
        assert len(result) == 2
        assert all(c.type == "fact" for c in result)
        assert result[0].id == "c1"
        assert result[1].id == "c3"

    def test_parse_empty_claims(self):
        """测试空claims不抛异常。"""
        analyst = DisclosureAnalyst()

        from agents.analysts.disclosure import _Payload
        payload = _Payload(claims=[])

        ctx = {"evidence_ids": []}
        result = analyst.parse(payload, ctx)

        assert len(result) == 0
        assert isinstance(result, list)

    def test_parse_all_facts(self):
        """测试全是fact的情况。"""
        analyst = DisclosureAnalyst()

        from agents.analysts.disclosure import _Payload
        payload = _Payload(claims=[
            Claim(id="c1", type="fact", text="事实1", evidence=["AN001"]),
            Claim(id="c2", type="fact", text="事实2", evidence=["AN002"])
        ])

        ctx = {"evidence_ids": ["AN001", "AN002"]}
        result = analyst.parse(payload, ctx)

        # 应该返回全部
        assert len(result) == 2
        assert result[0].id == "c1"
        assert result[1].id == "c2"


class TestDisclosureAnalystIntegration:
    """集成测试（需要LLM client实现后启用）。"""

    @pytest.mark.skip(reason="需要D-01 LLM client实现")
    def test_disclosure_e2e_with_real_data(self):
        """端到端测试：真实公告数据 → LLM → 验证输出。"""
        # 这个测试需要：
        # 1. LLM client实现（D-01）
        # 2. API key配置
        # 3. 真实数据库数据

        from data import db

        analyst = DisclosureAnalyst()
        docs = db.asof_docs("600519", "2025-01-04", k=5)

        ctx = {
            "task": "stock_outlook",
            "code": "600519",
            "as_of": "2025-01-04",
            "docs": docs,
            "evidence_ids": [d["art_code"] for d in docs],
            "financials": {}
        }

        # 运行分析师
        msg = analyst.run(ctx)

        # 验证输出
        assert msg.sender == "disclosure_analyst"
        assert msg.role == "analyst"
        assert all(c.type == "fact" for c in msg.claims)

        # 验证evidence_id都存在
        all_evidence_ids = set(d["art_code"] for d in docs)
        for claim in msg.claims:
            for eid in claim.evidence:
                assert eid in all_evidence_ids, f"幻觉evidence_id: {eid}"
