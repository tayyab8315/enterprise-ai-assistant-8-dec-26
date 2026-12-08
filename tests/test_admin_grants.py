from enterprise_assistant.admin_grants import build_grants


def test_dynamic_admin_grants_exclude_secrets():
    class Inspector:
        def get_table_names(self):
            return ["arbitrary_table", "another_table", "secret_only"]

        def get_columns(self, table):
            return [{"name": name} for name in {
                "arbitrary_table": ["id", "password_hash", "display_name"],
                "another_table": ["pk", "api_key"],
                "secret_only": ["token"],
            }[table]]

    grants, excluded, empty = build_grants(Inspector())
    assert {g.table_name: g.columns for g in grants} == {
        "arbitrary_table": ("id", "display_name"), "another_table": ("pk",)}
    assert all(g.row_policy.mode == "all" for g in grants)
    assert excluded["arbitrary_table"] == ["password_hash"]
    assert empty == ["secret_only"]
