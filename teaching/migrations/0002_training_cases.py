from django.db import migrations


def add_cases(apps, schema_editor):
    case = apps.get_model("teaching", "Case")
    for training_case in (
        dict(
            code="A01", version=1, title="基础会计：从单据到试算平衡", mode="individual",
            instructions=(
                "期初：银行存款借方 10,000 元，实收资本贷方 10,000 元。\n\n"
                "A01-01：行政办公用品以银行存款支付 600 元。\n"
                "A01-02：完成主营业务服务并收到银行转账 2,000 元。\n"
                "A01-03：从银行提取备用现金 500 元。\n\n"
                "提交三张凭证、总账和试算平衡表的文字结果。"
                "按简化口径处理，暂不考虑税额和期末损益结转。"
            ),
        ),
        dict(
            code="B01", version=1, title="财务分岗：模拟支付应付账款", mode="team",
            instructions=(
                "期初：银行存款借方 5,000 元，应付账款贷方 1,200 元，"
                "实收资本贷方 3,800 元。\n\n"
                "三人分别担任制单、审核和出纳，依据 B01-01 付款申请"
                "和 B01-02 模拟回执记录每个岗位的处理结果。\n\n"
                "提交小组的交接记录、付款分录和相关科目的期末余额。"
            ),
        ),
    ):
        code = training_case.pop("code")
        version = training_case.pop("version")
        case.objects.using(schema_editor.connection.alias).get_or_create(
            code=code, version=version, defaults=training_case
        )


class Migration(migrations.Migration):
    dependencies = [("teaching", "0001_initial")]
    operations = [migrations.RunPython(add_cases, migrations.RunPython.noop)]
