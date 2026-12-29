def check_sqlite_money(apps, schema_editor, app_label, models):
    """Stop an old SQLite database from carrying approximate values into the VND columns."""
    if schema_editor.connection.vendor != "sqlite":
        return
    with schema_editor.connection.cursor() as cursor:
        for name in models:
            model = apps.get_model(app_label, name)
            table = schema_editor.quote_name(model._meta.db_table)
            for field in model._meta.local_fields:
                if field.get_internal_type() != "DecimalField" or field.decimal_places != 0:
                    continue
                column = schema_editor.quote_name(field.column)
                cursor.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE typeof({column}) <> 'integer' "
                    f"OR {column} NOT BETWEEN %s AND %s",
                    [-999_999_999_999_999_999, 999_999_999_999_999_999],
                )
                invalid = cursor.fetchone()[0]
                if invalid:
                    raise RuntimeError(
                        f"{invalid} giá trị ở {table}.{column} cần được đối soát trước khi đổi kiểu lưu tiền."
                    )
