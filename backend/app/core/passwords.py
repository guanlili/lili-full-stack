"""密码强度策略：常见弱密码黑名单。

长度/复杂度之外，弱密码的最大来源是"热门密码"（泄露榜常客、键盘序列、
项目名相关）。黑名单按小写精确匹配，覆盖 8 位及以上（更短的已被
min_length 拦截）。需要更强策略的项目可替换为 zxcvbn 评分。
"""

from pydantic_core import PydanticCustomError

# 各年度泄露榜（RockYou / HaveIBeenPwned Top 1000 等）中出现频次最高、
# 且满足 8 位以上长度的密码；附带模板默认值 changethis
COMMON_PASSWORDS: frozenset[str] = frozenset(
    {
        "12345678",
        "123456789",
        "1234567890",
        "12345678910",
        "password",
        "password1",
        "password12",
        "password123",
        "password!",
        "password1!",
        "p@ssw0rd",
        "p@ssword1",
        "qwerty123",
        "qwertyuiop",
        "qwerty123!",
        "1q2w3e4r",
        "1qaz2wsx",
        "1qaz2wsx3edc",
        "qazwsx123",
        "zaq12wsx",
        "asdf1234",
        "asdfghjk",
        "abcd1234",
        "abc12345",
        "iloveyou1",
        "iloveyou!",
        "sunshine1",
        "princess1",
        "football1",
        "baseball1",
        "superman1",
        "batman123",
        "dragon123",
        "michael123",
        "jennifer1",
        "jordan123",
        "letmein123",
        "letmein1!",
        "welcome123",
        "welcome1!",
        "welcome2024",
        "welcome2025",
        "welcome2026",
        "admin1234",
        "admin12345",
        "administrator1",
        "admin@123",
        "root12345",
        "passw0rd",
        "passw0rd!",
        "passphrase1",
        "master123",
        "monkey123",
        "shadow123",
        "money1234",
        "freedom123",
        "whatever123",
        "trustno123",
        "changethis",
        "changeme123",
        "change_me1",
        "secret123",
        "test12345",
        "testing123",
        "temp12345",
        "guest12345",
        "user123456",
        "demo123456",
        "example123",
        "sample1234",
        "aaa123456",
        "qqq123456",
        "111111111",
        "000000000",
        "121212121",
        "112233445",
        "102030405",
        "123412340",
        "asdf1234!",
        "zxcv12345",
        "666666666",
        "888888888",
        "8888888888",
        "520520520",
        "131452013",
        "woaini520",
        "woaini131",
        "a12345678",
        "aa12345678",
        "abc123456",
        "a1234567",
        "14725836",
        "147258369",
        "159357258",
        "741852963",
        "987654321",
        "87654321",
        "9876543210",
        "159753258",
        "753951258",
        "qwe123456",
        "qq12345678",
        "taobao1234",
        "alibaba123",
        "baidu12345",
        "wang123456",
        "zhang123456",
        "li12345678",
        "chen123456",
        "yang123456",
        "huang123456",
        "zhao123456",
        "ceshi1234",
        "mima123456",
        "mima12345",
        "520131452",
        "aini1314520",
        "beijing2022",
        "shanghai123",
        "guangzhou1",
        "shenzhen123",
    }
)


def validate_password_not_common(password: str | None) -> str | None:
    """拒绝常见弱密码；供 pydantic field_validator 调用（ValueError → 422）。

    UserUpdate.password 等可选字段传 None 时直通，不参与校验。
    """
    if password is None:
        return password
    if password.lower() in COMMON_PASSWORDS:
        # 这条文案会原样出现在界面提示里：用中文，且用 PydanticCustomError 而不是 ValueError——
        # 后者会被 Pydantic 加上英文前缀 "Value error, "
        raise PydanticCustomError(
            "common_password", "密码过于常见，请换一个更难猜的密码"
        )
    return password
