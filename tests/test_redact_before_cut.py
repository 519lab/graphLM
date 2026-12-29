"""A private key in a file over the size cap is hidden in any layout.

The scanner hides whole keys before it cuts or skeletonises a file, while the
key's END line is still there. All through scan_project; keys are random bytes.
"""

import base64
import random
import re
import time

import pytest

from graphlm.limits import MAX_SOURCE_READ
from graphlm.parser import build_dependency_graph
from graphlm.scanner import scan_project

BODY = base64.b64encode(random.Random(7).randbytes(48 * 150)).decode()
RSA = "-----BEGIN RSA PRIVATE KEY-----", "-----END RSA PRIVATE KEY-----"
PGP = "-----BEGIN PGP PRIVATE KEY BLOCK-----", "-----END PGP PRIVATE KEY BLOCK-----"
HEADER_MARK = "[REDACTED:PRIVATE_KEY_HEADER]"
BS = "\\"
N = BS + "n"  # an escaped newline, as source code spells it


def _key(width=64, names=RSA, headers=()):
    return [names[0], *headers, *(BODY[i : i + width] for i in range(0, len(BODY), width)), names[1]]


KEY = _key()
ENCRYPTED = _key(headers=["Proc-Type: 4,ENCRYPTED", "DEK-Info: AES-128-CBC,0A1B2C3D", ""])


def _each(before, after, lines=KEY, sep="\n"):
    return sep.join(f"{before}{line}{after}" for line in lines)


LAYOUTS = {
    "plain.txt": "\n".join(KEY),
    "encrypted.txt": "\n".join(ENCRYPTED),
    "pgp.asc": "\n".join(_key(names=PGP, headers=["Version: GnuPG v2", "Comment: a b", ""])),
    "yaml_block.yaml": "tls:\n  k: |\n" + _each("    ", ""),
    "yaml_list.yaml": "k:\n" + _each("  - ", ""),
    "json_escaped.json": '{"k": "' + N.join(KEY) + '"}',
    "json_escaped_slash.json": '{"k": "' + N.join(KEY).replace("/", BS + "/") + '"}',
    "json_double_escaped.json": '{"k": "' + (BS + N).join(KEY) + '"}',
    "unicode_escape.json": '{"k": "' + (BS + "u" "000a").join(KEY) + '"}',
    "unicode_escape.rs": 'let k = "' + (BS + "u" "{a}").join(KEY) + '";',
    "url_encoded.txt": "k=" + "%0A".join(KEY),
    "array.js": "const k = [\n" + _each('  "', '",') + "\n];",
    "append.js": 'let k = "";\n' + _each('k += "', N + '";'),
    "byte_strings.rs": "let k = [\n" + _each('  b"', '",') + "\n];",
    "concat.java": "String k =\n" + _each('  "', N + '" +'),
    "append.java": _each('sb.append("', N + '");'),
    "strings.c": "const char *k =\n" + _each('  "', N + '"') + ";",
    "macro.c": "#define K \\\n" + _each('  "', N + '" ' + BS),
    "eol_concat.php": "$k = " + _each("'", "' . PHP_EOL ."),
    "echo.sh": _each('echo "', '" >> k'),
    "byte_strings.py": "k = (\n" + _each('  b"', N + '"') + "\n)",
    "raw_strings.py": "k = (\n" + _each('  r"', '"') + "\n)",
    "byte_list.py": "k = [\n" + _each('  b"', '",') + "\n]",
    "append.py": 'k = ""\n' + _each('k += "', N + '"'),
    "hash_comment.py": _each("# ", ""),
    "slash_comment.js": _each("// ", ""),
    "javadoc.java": "/**\n" + _each(" * ", "") + "\n */",
    "rem_comment.bat": _each("REM ", ""),
    "quoted_mail.txt": _each("> ", ""),
    "entity_newline.html": "&#10;".join(KEY),
    "entity_return.xml": "&#xD;\n".join(KEY),
    "br.html": "<br>".join(KEY),
    "paragraphs.html": _each("<p>", "</p>"),
    "line_numbers.txt": "\n".join(f"{i:4}  {line}" for i, line in enumerate(KEY, 1)),
    "grep_output.txt": "\n".join(f"conf/k:{i}:{line}" for i, line in enumerate(KEY, 1)),
    "no_separator.txt": "".join(KEY),
    "one_line.txt": " ".join(ENCRYPTED),
    "blank_lines.txt": "\n\n".join(KEY),
    "wrapped_12.txt": "\n".join(_key(12)),
    "wrapped_20.txt": "\n".join(_key(20)),
    "quoted_chunks_24.js": "k = [" + _each('"', '",', _key(24)) + "]",
}


def _scan(tmp_path, files, **options):
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    return {f.rel_path: f.content for f in scan_project(tmp_path, **options).file_fragments}


def _leaked(content):
    """Pieces of the key body, 8+ characters long, still in the content."""
    return [run for run in re.findall(r"[A-Za-z0-9+/]{8,}", content.replace(BS + "/", "/")) if run in BODY]


@pytest.mark.parametrize("skeleton", [True, False])
@pytest.mark.parametrize("cap", [1000, 4000])
def test_oversized_key_is_hidden_in_every_layout(tmp_path, skeleton, cap):
    found = _scan(tmp_path, LAYOUTS, skeleton=skeleton, max_file_chars=cap)
    assert found.keys() == LAYOUTS.keys()
    assert {name: _leaked(text)[:2] for name, text in found.items() if _leaked(text)} == {}


JOINED = "".join(KEY[1:-1])
FILLER = "def f():\n    pass\n" * 300
# The skeleton keeps the short constants and drops the END line.
SPLIT_KEYS = {
    "function.py": f'HEADER = "{RSA[0]}"\nBODY = "{JOINED}"\n\n\ndef pem():\n    return HEADER + BODY + "{RSA[1]}"\n',
    "method.py": f'class K:\n    HEADER = "{RSA[0]}"\n    BODY = "{JOINED}"\n\n    def pem(self):\n        return "{RSA[1]}"\n',
    "augmented.py": f'PEM = "{RSA[0]}{N}" {BS}\n    "{JOINED}"\nPEM += "{N}{RSA[1]}"\n',
    "docstring.py": f'"""{RSA[0]} {KEY[1]}\n' + "\n".join(KEY[2:]) + '\n"""\n',
    "constants.py": "\n".join(f'K{i} = "{line}"' for i, line in enumerate(KEY)) + "\n",
}


def test_key_split_across_a_python_file_is_hidden_from_its_skeleton(tmp_path):
    files = {name: text + "\nimport os\n\n\ndef kept():\n    pass\n\n\n" + FILLER for name, text in SPLIT_KEYS.items()}
    found = _scan(tmp_path, files)
    assert {name: _leaked(text)[:2] for name, text in found.items() if _leaked(text)} == {}
    for name, text in found.items():
        assert text.startswith(f"# [graphlm skeleton: bodies elided; {files[name].count(chr(10)) + 1} source lines]")
        assert "def kept():" in text


def test_import_edges_of_a_file_holding_a_key_come_from_disk(tmp_path):
    # The import sits between BEGIN and END, so only the original text has it.
    text = f'HEADER = "{RSA[0]}"\nimport other\nBODY = "{JOINED}{RSA[1]}"\n' + FILLER
    (tmp_path / "other.py").write_text("x = 1\n")
    (tmp_path / "k.py").write_text(text)
    scan = scan_project(tmp_path)
    edges = build_dependency_graph(scan.file_fragments, project_dir=tmp_path)
    assert [(e.from_path, e.to_path) for e in edges] == [("k.py", "other.py")]


def test_key_inside_the_read_bound_of_a_huge_file_is_hidden(tmp_path):
    text = LAYOUTS["array.js"] + "\n" + "x = 1\n" * (MAX_SOURCE_READ // 6 + 1)
    assert _leaked(_scan(tmp_path, {"huge.js": text})["huge.js"]) == []


@pytest.mark.parametrize("unit", ["-eyJaaaaaaaa", "-----BEGIN PRIVATE KEY-----\n"], ids=["jwt", "key_header"])
def test_hostile_megabyte_scans_quickly(tmp_path, unit):
    (tmp_path / "hostile.txt").write_text(unit * (1_000_000 // len(unit)))
    start = time.perf_counter()
    scan_project(tmp_path)
    assert time.perf_counter() - start < 3.0


def test_no_redact_still_sends_the_original_head(tmp_path):
    text = LAYOUTS["plain.txt"]
    assert _scan(tmp_path, {"k.txt": text}, redact_secrets=False)["k.txt"] == text[:4000]


H = "-----BEGIN PRIVATE KEY-----"
ORDINARY = {
    "else.py": f'if text:\n    header = "{H}"\nelse:\n    validatePrivateKeyHeader(text)\n',
    "try.py": f'header = "{H}"\ntry:\n    validatePrivateKeyHeader(text)\nexcept ValueError:\n    pass\n',
    "finally.py": f'try:\n    header = "{H}"\nfinally:\n    closePrivateKeyHandle(text)\n',
    "default.js": f'switch (t) {{\n  case "{H}":\n  default:\n    validatePrivateKeyHeader(t);\n}}\n',
    "typed_field.ts": f'class K {{\n  header = "{H}";\n  footer: string =\n    computePrivateKeyFooter();\n}}\n',
    "annotated.py": f'header = "{H}"\nfooter: str = (\n    computePrivateKeyFooter()\n)\n',
    "comment_blank_call.py": f"# {H}\n\nvalidatePrivateKeyHeader(text)\n",
    "indented_comment_call.py": f"def f(text):\n    # {H}\n    validatePrivateKeyHeader(text)\n",
    "prose_note.md": f"A key starts with {H}\nNote: see below.\n\nInternationalization is out of scope.\n",
}


@pytest.mark.parametrize("filler", ["", "value = 1\n" * 1000], ids=["small", "oversized"])
def test_code_mentioning_a_key_header_is_unchanged(tmp_path, filler):
    files = {name: text + filler for name, text in ORDINARY.items()}
    expected = {name: text[:4000].replace(H, HEADER_MARK) for name, text in files.items()}
    assert _scan(tmp_path, files, skeleton=False) == expected
