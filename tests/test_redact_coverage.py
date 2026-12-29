"""Redaction coverage: credential shapes that used to reach the model, ordinary
code that must stay readable, linear running time, and the never-read list.

All "secrets" here are inert placeholders in the shape of real credentials.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from graphlm.redact import _redact_secrets
from graphlm.sensitive_files import _is_sensitive_file
from graphlm.scanner import scan_project

# (case id, input, a substring of the secret that must not survive)
LEAKS = [
    ("django_key", "SECRET_KEY = 'django-insecure-9$k!x@w2#qz^v&8m*p(l)r+t=e'", "insecure-9$k"),
    ("sqlalchemy_driver", "url = 'postgresql+psycopg2://app:Pw0rdValue@db:5432/app'", "Pw0rdValue"),
    ("asyncpg", "postgresql+asyncpg://app:Pw0rdValue@db/app", "Pw0rdValue"),
    ("mssql", "mssql+pyodbc://sa:Pw0rdValue@sql/db", "Pw0rdValue"),
    ("basic_auth_url", "https://deploy:Pw0rdValue@artifacts.example.com/simple", "Pw0rdValue"),
    ("stripe", "stripe_key = sk_live_" "51HzAbCdEfGhIjKlMnOpQrStUv", "51HzAbCdEf"),
    ("openai", "OpenAI(api='sk-proj-" "AbCdEfGhIjKlMnOpQrStUvWxYz012345')", "AbCdEfGhIjKlMnOp"),
    ("slack", "SLACK = xoxb-" "1234567890-0987654321-AbCdEfGhIjKl", "0987654321"),
    ("google", "maps('AIza" "SyA1b2C3d4E5f6G7h8I9j0KlMnOpQrStUvW')", "SyA1b2C3"),
    ("gitlab", "glpat-" "AbCdEfGhIjKlMnOpQrSt", "AbCdEfGhIj"),
    (
        "jwt",
        "t = 'eyJhbGci" "OiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U'",
        "dozjgNryP4J3",
    ),
    ("bearer_json", '{"Authorization": "Bearer abcDEF123ghiJKL456mnoPQR"}', "abcDEF123"),
    ("basic_header", "Authorization: Basic dXNlcjpQdzByZFZhbHVl", "dXNlcjpQdzBy"),
    ("suffixed_name_yaml", "prod_db_password_value: s3cr3tVal9", "s3cr3tVal9"),
    ("short_token", 'token = "shortsecret123456789"', "shortsecret"),
    ("db_pass", 'db_pass = "Pw0rdValue"', "Pw0rdValue"),
    ("passphrase", 'passphrase = "correct horse battery staple"', "horse"),
    ("setdefault", 'os.environ.setdefault("DB_PASSWORD", "Pw0rdValue")', "Pw0rdValue"),
    ("php_define", "define('DB_PASSWORD', 'Pw0rdValue');", "Pw0rdValue"),
    ("environ_subscript", 'os.environ["API_TOKEN"] = "tok3nValue99"', "tok3nValue99"),
    # Shapes a fresh-context review found leaking (fixed in the same change).
    ("go_walrus", 'password := "Zx9kQ2mP7vL4"', "Zx9kQ2mP7vL4"),
    ("go_walrus_token", 'token := "Zx9kQ2mP7vL4"', "Zx9kQ2mP7vL4"),
    ("f_string", 'password = f"Zx9kQ2mP7vL4"', "Zx9kQ2mP7vL4"),
    ("triple_quoted", 'password = """Zx9kQ2mP7vL4"""', "Zx9kQ2mP7vL4"),
    ("escaped_quotes", 'password=\\"Zx9kQ2mP7vL4\\"', "Zx9kQ2mP7vL4"),
    ("bytes_prefix", 'SECRET_KEY = b"Zx9kQ2mP7vL4"', "Zx9kQ2mP7vL4"),
    ("hyphen_header", 'headers = {"X-Api-Key": "Zx9kQ2mP7vL4"}', "Zx9kQ2mP7vL4"),
    ("creds", 'creds = "Zx9kQ2mP7vL4"', "Zx9kQ2mP7vL4"),
    ("pw", 'pw = "Zx9kQ2mP7vL4"', "Zx9kQ2mP7vL4"),
    ("yaml_block", "password: |\n  Zx9kQ2mP7vL4\n", "Zx9kQ2mP7vL4"),
    ("yaml_folded", "secret: >-\n  Zx9kQ2mP7vL4\nnext: 1\n", "Zx9kQ2mP7vL4"),
    ("curl_u", "curl -u admin:Zx9kQ2mP7vL4 http://x", "Zx9kQ2mP7vL4"),
    ("auth_token_header", "Authorization: token Zx9kQ2mP7vL4abcdefgh", "Zx9kQ2mP7vL4"),
    ("netrc_line", "machine x login u password Zx9kQ2mP7vL4", "Zx9kQ2mP7vL4"),
    ("npm_authtoken", "//registry.npmjs.org/:_authToken=Zx9kQ2mP7vL4", "Zx9kQ2mP7vL4"),
    ("npm_auth", "_auth = Zx9kQ2mP7vL4", "Zx9kQ2mP7vL4"),
    ("js_template_literal", "const password = `Zx9kQ2mP7vL4`;", "Zx9kQ2mP7vL4"),
    ("js_template_token", "const apiToken = `Zx9kQ2mP7vL4`;", "Zx9kQ2mP7vL4"),
    ("yaml_block_crlf", "secret: |\r\n  Zx9kQ2mP7vL4\r\n", "Zx9kQ2mP7vL4"),
    ("unterminated_triple", 'password = """Zx9kQ2mP7vL4', "Zx9kQ2mP7vL4"),
    ("netrc_indented", "  machine x login u password Zx9kQ2mP7vL4", "Zx9kQ2mP7vL4"),
    ("slack_webhook", "https://hooks.slack.com/services/T0001/B0002/Zx9kQ2mP7vL4", "Zx9kQ2mP7vL4"),
    (
        "pgp_block",
        "-----BEGIN PGP PRIVATE KEY BLOCK-----\nlQOYBF0AAAABCDEF\n-----END PGP PRIVATE KEY BLOCK-----",
        "lQOYBF0AAAAB",
    ),
]

# Ordinary source lines: redaction must leave them byte-identical.
SAFE = [
    "password = get_password()",
    "def check_password(self, raw_password):",
    "bypass = compute_bypass(flag)",
    "compass_heading = 270",
    "sort_key = 'created_at'",
    "TOKEN_URL = 'https://oauth.example.com/token'",
    "passthrough = True",
    "from django.contrib.auth.hashers import make_password",
    "password_field = forms.CharField(max_length=128)",
    "url = f'postgres://{user}@{host}/{db}'",
    "keyboard_layout = 'us'",
    "headers = {'Authorization': f'Bearer {token}'}",
    "git clone https://github.com/org/repo.git",
    "commit = 'd01389153b5e2c8ed3ed5b00408eae0188fe3a71'",
    'token.markup = "########"[:level]',
    '__slots__ = ("rel_path", "content", "estimated_tokens", "line_count")',
    'API_KEY_ENV = "TYPESAFE_API_KEY"',
    "LLM_MAX_OUTPUT_TOKENS = 128000",
    "self.pass1_context_tokens = pass1_context_tokens",
    "MLKEM768X25519PrivateKey = rust_openssl.hpke.MLKEM768X25519PrivateKey",
    '"""Basic introspection of modules."""',
    "pwd = os.getcwd()",
    "password: str",
    # Code a fresh-context review found altered (fixed in the same change).
    'user.password = form.cleaned_data["password"]',
    "$password = $_POST['password'];",
    'password = obj["password"]',
    "password = settings.DB_PASSWORD",
    "password = self.password",
    "password: process.env.DB_PASSWORD,",
    "password = args.password,",
    "password = x if y else z",
    "password = lambda: 1",
    "password = await get()",
    "password = new Foo()",
    "password = [a, b]",
    "password = {a: 1}",
    "password: !vault |",
    'SECRET_NAME = "my-app-secret1"',
    'secret_arn = "arn:aws:secretsmanager:us-east-1:123:secret:x1"',
    'SECRET_BACKEND = "django.contrib.auth.backends.ModelBackend1"',
    'private_key_path = "/etc/ssl/private/key1.pem"',
    'pass_through = "abc12345def"',
    "secret_name: my-secret-v2",
    "token_url: https://auth.example.com/v2/token",
    'passwordless = "magic-link-2"',
    'password_min_length = "8chars+"',
    "token: str = Field(...)",
    "max_tokens: 4096",
    "ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 8",
    "secret_string = var.db_password",
    "password_file: /run/secrets/db",
    "password = getpass.getpass()",
    "password = os.environ.get('DB_PASSWORD')",
    "credit_card = 'visa1234x'",
    "git push -u origin main",
    "docker run -u 1000:1000 img",
    "the machine run password check",
    "curl -u $USER:$PASS https://x",
    "Authorization: token auth_flow_description",
    'token = f"{prefix}-{id}-1"',
    'pwd = "/home/user1/work"',
    "const password = `${process.env.PW}`;",
]


# --------------------------------------------------------------------------- #
# Every member of every alternation in the rules. The lists are literal, not
# read from redact.py: dropping a member there must fail here.
# --------------------------------------------------------------------------- #
V = "Zx9kQ2mP7vL4"  # a digit and letters, as the quoted-literal rule requires
LETTERS = "QwErTyUiOpAsDfGhJkLzXcVbNmQwErTyUiOp"  # 36 long, no digit
SLASHED = "Pw0rd/Value"  # only the named-scheme rule accepts a "/" in the password
KEY_BODY = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
PEM_KINDS = ["", "ENCRYPTED ", "RSA ", "EC ", "DSA ", "OPENSSH "]
KEY_LABELS = [f"{kind}PRIVATE KEY" for kind in PEM_KINDS] + ["PGP PRIVATE KEY BLOCK"]

# family -> (marker, secret, one text per member)
MEMBERS = {
    "github_prefixes": (
        "[REDACTED:GITHUB_TOKEN]", LETTERS,
        [f"see {p}_{LETTERS}" for p in ("ghp", "gho", "ghu", "ghs", "ghr", "github_pat")],
    ),
    "vendor_prefixes": (
        "[REDACTED:TOKEN]", LETTERS[:20],
        [f"see {p}{LETTERS}" for p in ("sk_" "live_", "sk_" "test_", "rk_" "live_", "rk_" "test_")]
        + [f"see {p}{LETTERS}" for p in ("sk" "-", "sk" "-proj-", "sk" "-ant-api03-")]
        + [f"see xox{c}-{LETTERS}" for c in "abposr"]
        + ["see AI" f"za{LETTERS[:35]}", "see gl" f"pat-{LETTERS}", "see np" f"m_{LETTERS}"]
        + ["see pypi" f"-AgE{LETTERS}{LETTERS}", "see S" f"G.{LETTERS[:22]}.{LETTERS}{LETTERS[:7]}"]
        + ["see ey" f"J{LETTERS}.ey" f"J{LETTERS}.{LETTERS}"],
    ),
    "aws_secret_names": (
        "[REDACTED:AWS_SECRET_KEY]", LETTERS,
        [f"{n} {LETTERS}/+12" for n in ("aws_secret_access_key", "AWS_SECRET_KEY", "aws_secret key")]
        + [f"aws_secret_access_key{sep}{LETTERS}/+12" for sep in ("=", ": ", " = ")],
    ),
    "webhook_hosts": (
        "[REDACTED:WEBHOOK]", V,
        [f"https://{h}/1234/{V}" for h in (
            "hooks.slack.com/services", "discord.com/api/webhooks", "discordapp.com/api/webhooks")],
    ),
    "key_blocks": (
        "[REDACTED:PRIVATE_KEY]", KEY_BODY,
        [f"-----BEGIN {k}-----\n{KEY_BODY}\n-----END {k}-----" for k in KEY_LABELS],
    ),
    "key_blocks_missing_end": (
        "[REDACTED:PRIVATE_KEY_HEADER]\n[REDACTED:PRIVATE_KEY_BODY]", KEY_BODY,
        [f"-----BEGIN {k}-----\n{KEY_BODY}\n{KEY_BODY}" for k in KEY_LABELS],
    ),
    "key_blocks_missing_begin": (
        "[REDACTED:PRIVATE_KEY_HEADER]", "-----END",
        [f"-----END {k}-----" for k in KEY_LABELS],
    ),
    "connection_schemes": (
        "[REDACTED:CONN_STRING_PASSWORD]", SLASHED,
        [f"{s}://app:{SLASHED}@db/app" for s in (
            "mysql", "postgres", "postgresql", "mongodb", "mongodb+srv", "redis", "rediss", "amqp", "amqps")],
    ),
    # A suffix keeps the plain password/passwd/pwd rule out of the way.
    "password_names": (
        "[REDACTED:PASSWORD]", "correct horse",
        [f'{n} = "correct horse"' for n in (
            "password_prod", "passwd_prod", "passphrase_prod", "db_pass", "pwd_prod", "db_pw")],
    ),
    "plain_password_names": (
        "[REDACTED:PASSWORD]", "correcthorse",
        [f"{n}: correcthorse" for n in ("password", "passwd", "pwd")]
        + [f'{n}=\\"correcthorse\\"' for n in ("password", "passwd", "pwd")]
        + ["passwd=\\'correcthorse\\'"],
    ),
    # A dotted value looks like a class path to every rule but the plain one.
    "go_walrus_passwords": (
        "[REDACTED:PASSWORD]", "horse",
        ['password := "correct.horse.battery"', "password := 'correct.horse.battery'",
         'password := \\"correct horse\\"'],
    ),
    "passwords_holding_an_escaped_quote": (
        "[REDACTED:PASSWORD]", "horse",
        [f'{n} = "correct \\" horse"' for n in ("password", "db_pass")],
    ),
    "template_literal_passwords": (
        "[REDACTED:PASSWORD]", "correct horse",
        [f"const {n} = `correct horse`;" for n in ("password", "passwd", "dbPassword", "db_pass")],
    ),
    # Only the plain rule lets a quoted value span lines.
    "multiline_quoted_passwords": (
        "[REDACTED:PASSWORD]", "horse",
        [f"{n} = {q}correct\nhorse{q}" for n in ("password", "passwd", "pwd") for q in "\"'"],
    ),
    "secret_names": (
        "[REDACTED:SECRET]", V,
        [f'{n} = "{V}"' for n in (
            "secret", "app_token", "credential", "api_key", "api-key", "apikey", "access_key", "access-key",
            "accesskey", "private_key", "private-key", "privatekey", "client_secret", "creds", "db_cred")],
    ),
    "long_value_names": (
        "[REDACTED:SECRET]", LETTERS,
        [f"{n} = {LETTERS}" for n in (
            "x_secret_x", "x_token_x", "x_key_x", "x_password_x", "x_credential_x", "x_auth_x")],
    ),
    "assignment_operators": (
        "[REDACTED:SECRET]", V,
        [f'"token"{op}"{V}"' for op in (" = ", " := ", ": ", " => ")],
    ),
    "string_prefixes": (
        "[REDACTED:SECRET]", V,
        [f'token = {p}"{V}"' for p in ("b", "B", "r", "R", "f", "F", "u", "U", "rb")],
    ),
    # The `null` start makes the plain password rule skip `_password`.
    "npm_auth_names": (
        "[REDACTED:SECRET]", V,
        [f"//npm.example.test/:{n}{V}" for n in ("_authToken=", "_auth=", "_password=null")],
    ),
    "netrc_and_curl_forms": (
        "[REDACTED:PASSWORD]", V,
        [f"machine x login u password {V}", f"machine x password {V}",
         f"curl -u admin:{V} http://x", f"curl --user admin:{V} http://x"],
    ),
    "yaml_block_indicators": (
        "[REDACTED:SECRET]", "correct horse",
        [f"db_password: {i}\n  correct horse\n" for i in ("|", ">", "|-", ">+", "|2", "!!str |")]
        + ["db_password: |\n  correct horse"],  # cut off before the newline
    ),
}


@pytest.mark.parametrize("family", MEMBERS)
def test_every_member_is_redacted_with_its_marker(family):
    marker, secret, texts = MEMBERS[family]
    out = {text: _redact_secrets(text) for text in texts}
    assert {t: o for t, o in out.items() if secret in o or marker not in o} == {}


# Rules with a length bound must still hide a value of a realistic long size.
@pytest.mark.parametrize("text", [
    pytest.param('password = """' + "correct\n" * 500 + 'horse"""', id="triple_quoted_4096"),
    pytest.param("dbPassword = `" + "correct " * 60 + "horse`", id="template_password_512"),
    pytest.param("appToken = `" + "Zx9k" * 120 + "horse`", id="template_secret_512"),
    pytest.param("postgres://app:" + "Pw0/" * 120 + "horse@db/app", id="connection_string_512"),
])
def test_long_values_are_redacted(text):
    assert "horse" not in _redact_secrets(text)


# Names and schemes match in any case: one text per case-insensitive rule.
OTHER_CASE = [
    pytest.param(f"API_KEY={LETTERS[:24]}", LETTERS[:24], id="api_key"),
    pytest.param(f"HTTPS://HOOKS.SLACK.COM/SERVICES/1/{V}", V, id="webhook"),
    pytest.param('DB_PASSWORD = """correct\nhorse"""', "horse", id="triple_quoted"),
    pytest.param('DB_PASSWORD = """correct horse', "horse", id="unterminated_triple"),
    pytest.param('PASSWORD := "correct.horse.battery"', "horse", id="double_quoted"),
    pytest.param("PASSWORD := 'correct.horse.battery'", "horse", id="single_quoted"),
    pytest.param('PASSWORD=\\"correct horse\\"', "horse", id="escaped_quotes"),
    pytest.param("PASSWORD: correcthorse", "horse", id="unquoted_password"),
    pytest.param(f"authorization: bearer {V}{V}", V, id="bearer"),
    pytest.param(f"authorization: token {V}{V}", V, id="token_header"),
    pytest.param("authorization: basic dXNlcjpQdzByZFZhbHVl", "dXNlcjpQ", id="basic"),
    pytest.param(f"//npm.example.test/:_AUTHTOKEN={V}", V, id="npm"),
    pytest.param(f"MACHINE x LOGIN u PASSWORD {V}", V, id="netrc"),
    pytest.param("DB_PASSWORD: |\n  correct horse\n", "horse", id="yaml_block"),
    pytest.param('DB_PASS = "correct horse"', "horse", id="password_family"),
    pytest.param(f"APP_TOKEN: {V}", V, id="unquoted_secret"),
    pytest.param(f"X_KEY_X = {LETTERS}", LETTERS, id="long_value"),
]


@pytest.mark.parametrize("text,secret", OTHER_CASE)
def test_names_match_in_any_case(text, secret):
    assert secret not in _redact_secrets(text)


PGP_BEGIN = "-----BEGIN PGP PRIVATE KEY BLOCK-----"
RSA_BEGIN = "-----BEGIN RSA PRIVATE KEY-----"
ENCRYPTED_RSA = [RSA_BEGIN, "Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,00", "", KEY_BODY, KEY_BODY]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("\n".join([PGP_BEGIN, "", KEY_BODY, KEY_BODY]), id="pgp_armor"),
        pytest.param(
            "\n".join([PGP_BEGIN, "Version: GnuPG v2", "Comment: a b", "", KEY_BODY, KEY_BODY]), id="pgp_headers"),
        pytest.param("\n".join(ENCRYPTED_RSA), id="encrypted_rsa"),
        pytest.param("\r\n".join(ENCRYPTED_RSA), id="encrypted_rsa_crlf"),
        pytest.param("tls.key: |\n    " + "\n    ".join(ENCRYPTED_RSA), id="yaml_indented"),
        pytest.param('{"k": "' + "\\n".join([RSA_BEGIN, KEY_BODY, KEY_BODY]), id="json_escaped"),
        pytest.param('{"k": "' + "\\r\\n".join(ENCRYPTED_RSA), id="json_escaped_encrypted_crlf"),
        pytest.param("\n".join([RSA_BEGIN + " ", KEY_BODY + " ", KEY_BODY]), id="trailing_spaces"),
        pytest.param("\n# ".join(["# " + RSA_BEGIN, KEY_BODY, KEY_BODY]), id="commented_out"),
        pytest.param("\n// ".join("// " + x if i == 0 else x for i, x in enumerate(ENCRYPTED_RSA)), id="commented_encrypted"),
        pytest.param(f'k = ("{RSA_BEGIN}\\n"\n     "{KEY_BODY}\\n"\n     "{KEY_BODY}', id="concatenated_strings"),
        pytest.param('"' + '\\n" +\n  "'.join(ENCRYPTED_RSA), id="concatenated_encrypted"),
        pytest.param(f'["{RSA_BEGIN}",\n "{KEY_BODY}",\n "{KEY_BODY}', id="array_of_lines"),
        pytest.param("\n".join([RSA_BEGIN, KEY_BODY, "", KEY_BODY]), id="blank_line_inside_the_body"),
        pytest.param(" ".join([RSA_BEGIN, KEY_BODY, KEY_BODY]), id="joined_on_one_line"),
        pytest.param(" ".join(ENCRYPTED_RSA), id="encrypted_on_one_line"),
        pytest.param("%0A".join([RSA_BEGIN, KEY_BODY, KEY_BODY]), id="url_encoded"),
        pytest.param("\\\\n".join([RSA_BEGIN, KEY_BODY, KEY_BODY]), id="double_escaped"),
    ],
)
def test_truncated_key_body_is_redacted(text):
    out = _redact_secrets(text)
    assert KEY_BODY not in out
    assert "[REDACTED:PRIVATE_KEY_BODY]" in out


@pytest.mark.parametrize("after", [
    "\n\nkind: Secret\nname: demo\n\nThe header above is only an example.\n",
    '"):\n    internationalizationHelper(text)\n',
    '"):\n    raiseUnsupportedPrivateKeyFormatException(text)\n',
    '"\nPEM_FOOTER = None\n\ndef loadPrivateKeyFromDiskOrVault2(path): ...\n',
    '", secondHeaderConstantName2]\n',
])
def test_text_after_a_bare_key_header_is_kept(after):
    assert _redact_secrets(RSA_BEGIN + after) == "[REDACTED:PRIVATE_KEY_HEADER]" + after


# Lines each exemption keeps readable; without it the line would be redacted.
EXEMPT = {
    "metadata_suffixes": [f'secret_{s} = "my-thing-v12"' for s in (
        "name", "names", "arn", "path", "file", "dir", "url", "uri", "id", "ids", "backend", "class", "type",
        "length", "len", "min", "max", "ttl", "header", "field", "label", "env", "prefix", "suffix", "expiry",
        "expires", "expire", "timeout", "count", "size", "format", "version", "var", "mode", "hint")],
    "metadata_separators": [f'secret{sep}name = "my-thing-v12"' for sep in "_.-"],
    "camel_case_metadata": [f'secret{s} = "my-thing-v12"' for s in (
        "Name", "Path", "Url", "Uri", "Id", "Arn", "File", "Type", "Length")],
    "references": [f'password_prod = "{ref}"' for ref in (
        "vault://kv/db", "${VAULT_PW}", "{{ vault_pw }}", "%(vault_pw)s", "/run/pw", "./pw", "../pw", "~/pw",
        "arn:aws:x", "C:\\pw", "app.auth.Hasher")]
    + [f"password = {q}{path}{q}" for q in "\"'" for path in ("/run/pw", "~/pw")],
    "literal_values": [f"password = {v}" for v in ("none", "null", "false", "true")],
    "code_starts": [f"password {v}" for v in (
        "== other", ":: Text", "= !flag", ": |", ": >", "= &buf", "= *ptr", "= {a: 1}", "= \\", "= $other",
        ": <from-vault>")],
    "code_keywords": [f"password = {v}" for v in (
        "lambda: 1", "await get()", "new Foo()", "not x", "yield", "function (x)", "async () => x")],
    "type_annotations": [f"password: {v}" for v in (
        "str", "bytes", "int", "float", "bool", "Any", "Optional", "SecretStr", "SecretBytes")],
    "expressions": [f"password = x {op} y" for op in ("if", "else", "and", "or", "for", "in", "is")],
    "pass_through_names": ['pass_through = "abc12345def"', 'pass-thru = "abc12345def"', 'passthru = "abc12345def"'],
}


@pytest.mark.parametrize("family", EXEMPT)
def test_every_exempt_form_is_untouched(family):
    out = {line: _redact_secrets(line) for line in EXEMPT[family]}
    assert {line: o for line, o in out.items() if o != line} == {}


@pytest.mark.parametrize(
    "text,expected",
    [
        ('password = """Zx9kQ2mP7vL4"""', 'password = """[REDACTED:PASSWORD]"""'),
        ("password = \'\'\'Zx9kQ2mP7vL4\'\'\'", "password = \'\'\'[REDACTED:PASSWORD]\'\'\'"),
        ('password = b"Zx9kQ2mP7vL4"', 'password = b"[REDACTED:PASSWORD]"'),
    ],
)
def test_quotes_and_prefix_keep_their_shape(text, expected):
    assert _redact_secrets(text) == expected


@pytest.mark.parametrize("case,text,secret", LEAKS, ids=[c[0] for c in LEAKS])
def test_credential_shape_is_redacted(case, text, secret):
    out = _redact_secrets(text)
    assert secret not in out, out
    assert "[REDACTED:" in out


@pytest.mark.parametrize("line", SAFE)
def test_ordinary_code_is_untouched(line):
    assert _redact_secrets(line) == line


def test_original_markers_are_stable():
    # The original rules keep their markers (tests and users key on them).
    assert "[REDACTED:API_KEY]" in _redact_secrets('api_key: "sk-' 'AbCdEfGhIjKlMnOpQrStUvWx"')
    assert "[REDACTED:GITHUB_TOKEN]" in _redact_secrets("ghp_" + "A" * 36)
    assert "[REDACTED:PASSWORD]" in _redact_secrets('password = "x y z"')


# --------------------------------------------------------------------------- #
# Linear time on hostile input (the PEM rule took ~109 s on 1.1 MB before)
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "unit",
    [
        "-----BEGIN PRIVATE KEY-----" + "\\" * 2000,
        "-----BEGIN PRIVATE KEY----- a: ",
        "-----BEGIN PRIVATE KEY-----" + "\nab: c" * 60000,
        "-----BEGIN PRIVATE KEY-----" + "\n" * 2000,
        "-----BEGIN PRIVATE KEY-----" + "\n \t " * 1000,
        "-----BEGIN PRIVATE KEY-----" + " " * 5000,
        "-----BEGIN PRIVATE KEY-----" + "\nab: c" * 1000,
        "-----BEGIN PRIVATE KEY-----" + "\\n" * 2000 + "a" * 15,
        "-----BEGIN PRIVATE KEY-----\n",
        "-----BEGIN PGP PRIVATE KEY BLOCK-----\n",
        "a.",
        "a-",
        "x_pass_",
        "token",
        "token='",
        "a://b:",
        "password_x: \n",
        # The two the review found (both were original rules).
        "aws_secret_key ",
        "redis://",
        'password = """',
        'password=\\"',
        "curl -u ",
        ":_authToken=",
        "secret_name_",
        "password = a.",
        "password = `",
        "secret: |\r\n",
        'password = """x\n',
        "machine ",
    ],
)
def test_redaction_is_linear_on_adversarial_input(unit):
    text = unit * (400_000 // len(unit))
    start = time.perf_counter()
    _redact_secrets(text)
    assert time.perf_counter() - start < 3.0


# --------------------------------------------------------------------------- #
# Never-read list
# --------------------------------------------------------------------------- #
NEVER_READ = [
    ".bash_history", ".zsh_history", ".psql_history", ".mysql_history", ".python_history",
    "prod.tfvars", "prod.tfvars.json", "terraform.tfstate", "terraform.tfstate.backup",
    ".kube/config", ".docker/config.json", ".config/gh/hosts.yml", ".git-credentials",
    "wp-config.php", "secring.gpg", "vault.kdbx",
    ".kube/config.bak", ".kube/config.yaml", ".docker/config.json.bak",
    "server.key.txt", "id_rsa_backup", "id_ed25519_old", "netrc.txt", "pgpass",
]
# One name per list member.
NEVER_READ_MEMBERS = {
    "extensions": [f"deploy{e}" for e in (
        ".pem", ".key", ".crt", ".cert", ".p12", ".pfx", ".jks", ".keystore", ".cer", ".ppk", ".gpg", ".pgp",
        ".kdbx", ".tfvars", ".tfstate", ".env")],
    "dotless_env_names": ["env.local", "env.production", "env.staging", "env.secret"],
    "name_globs": [
        "app-secret.yaml", "credentials.json", "private.yaml", "passwords.txt", "token.json", "api-key.json",
        "auth_key.json"],
    "ssh_keys": ["id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "id_ecdsa_sk", "id_ed25519_sk"],
    "renamed_ssh_keys": ["id_rsa_old", "id_dsa_old", "id_ecdsa_old", "id_ed25519_old"],
    "credential_files": [
        ".netrc", "_netrc", ".pgpass", ".htpasswd", ".npmrc", ".yarnrc", ".yarnrc.yml", ".pypirc",
        ".git-credentials", "wp-config.php", ".flaskenv"],
    "dotless_credential_files": ["netrc", "pgpass", "htpasswd", "pypirc", "git-credentials"],
    "credential_paths": [".kube/config", ".docker/config.json", "gh/hosts.yml"],
    "histories": [".bash_history", ".history", ".histfile", ".zhistory"],
    "backup_forms": [
        ".npmrc.bak", ".npmrc-orig", ".npmrc~", "#.npmrc#", "app.jks.bak", "app.jks.old", "app.jks~",
        "app.jks-orig", "#app.jks#", "app.env~", "#id_ecdsa_sk#", "#id_ed25519_sk#",
        "#.yarnrc.yml#", ".jks.bak", ".jks.old"],
    "upper_case_names": [
        "SERVER.KEY", "ENV.LOCAL", "ID_RSA.BAK", ".ENV.QA", ".Kube/config", "SERVER.KEY.txt", "server.key.2024.txt"],
}
STILL_READ_MEMBERS = {
    "source_files_named_like_secrets": [f"token{e}" for e in (
        ".py", ".js", ".ts", ".jsx", ".tsx", ".rb", ".go", ".rs", ".java", ".cs", ".cpp", ".c", ".h", ".hpp",
        ".cc", ".cxx", ".hh", ".hxx", ".php")],
    "templates": [
        f"{base}.{s}" for base in (".env", "app.env", "prod.tfvars")
        for s in ("example", "sample", "template", "dist")],
    "docs_about_credential_files": ["netrc.md", "netrc.rst", "netrc.adoc"],
}
STILL_READ = [
    "Lib/netrc.py", "id_rsa.pub", "id_rsa_backup.pub", "config.json", "kube/config.yaml",
    "docker/config.json", "history.py", "README.md", ".env.example", "foo.env.example",
    "server.py", "my.key.py", "notes.txt",
    "README.asc", "docs/guide.asc", "SHA256SUMS.asc", "server.key.pub",
    "example.tfvars.example", "docs/netrc.md", "src/docker/config.json",
]


@pytest.mark.parametrize("name", NEVER_READ)
def test_secret_bearing_file_is_never_read(name):
    assert _is_sensitive_file(Path(name))


@pytest.mark.parametrize("family", NEVER_READ_MEMBERS)
def test_every_never_read_member_is_skipped(family):
    assert [n for n in NEVER_READ_MEMBERS[family] if not _is_sensitive_file(Path(n))] == []


@pytest.mark.parametrize("family", STILL_READ_MEMBERS)
def test_every_exempt_file_is_still_read(family):
    assert [n for n in STILL_READ_MEMBERS[family] if _is_sensitive_file(Path(n))] == []


@pytest.mark.parametrize("name", STILL_READ)
def test_ordinary_file_is_still_read(name):
    assert not _is_sensitive_file(Path(name))


def test_scan_sends_redacted_fragments(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "settings.py").write_text("\n".join(text for _, text, _ in LEAKS) + "\n")
    (proj / ".bash_history").write_text("export X=1\n")
    frag = next(f for f in scan_project(proj).file_fragments if f.rel_path == "settings.py")
    for case, _, secret in LEAKS:
        assert secret not in frag.content, case
    assert ".bash_history" not in scan_project(proj).tree
