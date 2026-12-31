"""Decides which files a model may see. Models work in a copy that holds code only: no secrets, databases, data files or people's details."""
import os
import re
import shutil

CODE = set("""go js mjs cjs jsx ts mts cts tsx svelte vue css scss less html htm tmpl gohtml py sh bash zsh sql md txt yml yaml toml json jsonc
rb php java kt swift rs c h cpp hpp lua graphql gql proto xml svg webmanifest mod sum plist gs""".split())
NAMES = {"Makefile", "Dockerfile", "Procfile", "LICENSE", ".gitignore", ".dockerignore", ".editorconfig", ".nvmrc", ".npmrc.example"}
MAX_BYTES = 400_000

SECRET_NAME = re.compile(r"(^|/)(\.env($|\.)|\.npmrc$|\.netrc$|id_(rsa|ed25519|ecdsa))|\.(pem|key|p12|pfx|jks|keystore|crt|cer|db|sqlite3?|dump|bak)$"
                         r"|(^|/)[^/]*(credential|secret|service[-_]?account)[^/]*\.(json|ya?ml|toml|txt|xml|plist)$", re.I)
DATA_PLACE = re.compile(r"(^|/)(data|datasets?|exports?|dumps?|backups?|uploads?|reports?_out|private)/.*\.(json|jsonc|txt|md|xml|html?|sql|ya?ml)$"
                        r"|(^|/)(seeds?|dump|backup)[^/]*\.(sql|json|ya?ml)$"
                        r"|(^|/)graphify-out/", re.I)

SECRET_TEXT = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}|\bsk-[A-Za-z0-9_\-]{24,}|\bAIza[0-9A-Za-z_\-]{35}\b"
    r"|\bxox[abprs]-[A-Za-z0-9\-]{10,}|\bya29\.[A-Za-z0-9_\-]{20,}|\bsbp_[a-f0-9]{30,}|\bGOCSPX-[A-Za-z0-9_\-]{20,}|\bntn_[A-Za-z0-9]{30,}"
    r"|\beyJ[A-Za-z0-9_\-]{15,}\.eyJ[A-Za-z0-9_\-]{15,}\.[A-Za-z0-9_\-]{15,}"
    r"|\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?)://[^\s:/@\"'<>{}$]+:[^\s@\"'<>{}$]{6,}@(?!localhost|127\.0\.0\.1|db[:/]|postgres[:/]|mysql[:/]|host[:/])")
ASSIGNED = re.compile(r"(?i)[\w\-]*(?:secret|passw(?:or)?d|api[_-]?key|auth[_-]?key|access[_-]?key|private[_-]?key|token)[\w\-]*[\"']?\s*(?:[:=]|=>|:=)\s*[\"'`]([^\"'`\s]{16,})[\"'`]")
PHONE = re.compile(r"(?<![\d.\-/#])(?:\+?91[\- ]?)?[6-9]\d{4}[\- ]?\d{5}(?![\d.\-])")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@(?!example\.|test\.|localhost)[A-Za-z0-9\-]+\.[A-Za-z]{2,}\b")
AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3} \d{4} \d{4}(?!\d)")
ROWS = re.compile(r"(?im)^\s*(?:insert\s+into\b|\(\s*(?:'[^']*'|\d+|null)\s*,.*\)\s*[,;])")


LOCKS = ("package-lock.json", "pnpm-lock.yaml", "yarn.lock", "go.sum", "go.mod")
FILE_AT = re.compile(r"\.(png|jpe?g|svg|webp|gif|avif)$", re.I)


def looks_random(s):
    """A real key mixes letters and digits; a placeholder or a variable name does not."""
    if re.search(r"(?i)example|your|change|placeholder|xxx|\.\.\.|\$\{|\{\{|process\.|test|dummy|sample|fake", s):
        return False
    return bool(re.match(r"^[A-Za-z0-9+/=_\-.:]+$", s)) and len(re.findall(r"\d", s)) >= 3 and len(re.findall(r"[A-Za-z]", s)) >= 6 and len(set(s)) >= 10


def is_dummy_phone(s):
    d = re.sub(r"\D", "", s)[-10:]
    return len(set(d)) <= 4 or d in ("9876543210", "9123456789", "9812345678", "9898989898")


def why_withheld(name, data):
    """Why a file must not be shown to a model, or '' when it is safe. data is the file's bytes."""
    base = os.path.basename(name)
    ext = base.rsplit(".", 1)[-1].lower() if "." in base.lstrip(".") else ""
    if SECRET_NAME.search(name):
        return "secret, certificate or database"
    if DATA_PLACE.search(name):
        return "data folder"
    if base not in NAMES and ext not in CODE:
        return "not code"
    if len(data) > MAX_BYTES:
        return "too large to be hand-written code"
    if b"\0" in data[:8000]:
        return "binary"
    text = data.decode("utf-8", "replace")
    if SECRET_TEXT.search(text) or any(looks_random(m) for m in ASSIGNED.findall(text)):
        return "contains what looks like a secret"
    if base in LOCKS:
        return ""
    phones = {p for p in PHONE.findall(text) if not is_dummy_phone(p)}
    mails = set(EMAIL.findall(text))
    if len(phones) >= 4 or len(mails) >= 8 or len(set(AADHAAR.findall(text))) >= 2:
        return "contains people's contact details"
    if ext == "sql" and len(ROWS.findall(text)) >= 40:
        return "contains data rows"
    return ""


def scrub(text):
    """For command output that goes back to a model: hides secrets and contact details."""
    text = SECRET_TEXT.sub("[hidden]", text)
    text = ASSIGNED.sub(lambda m: m.group(0).replace(m.group(1), "[hidden]") if looks_random(m.group(1)) else m.group(0), text)
    return AADHAAR.sub("[number]", EMAIL.sub("[email]", PHONE.sub("[phone]", text)))


def mask(text, masks):
    """Swaps phone numbers and email addresses for stand-ins, the same one each time, and records them in masks {stand-in: real}."""
    back = {v: k for k, v in masks.items()}

    def swap(real, make):
        if real not in back:
            n = len(masks) + 1
            while make(n) in text:
                n += 1
            back[real] = make(n)
            masks[make(n)] = real
        return back[real]
    text = PHONE.sub(lambda m: m.group(0) if is_dummy_phone(m.group(0)) else swap(m.group(0), lambda n: "90000%05d" % n), text)
    return EMAIL.sub(lambda m: m.group(0) if FILE_AT.search(m.group(0)) or m.group(0).endswith(".invalid")
                     else swap(m.group(0), lambda n: "person%d@masked.invalid" % n), text)


def unmask(text, masks):
    # Longest first, so person1 is not found inside person12.
    for fake in sorted(masks, key=len, reverse=True):
        text = text.replace(fake, masks[fake])
    return text


def make_view(tree, files, dest, masks=None):
    """Copies the safe files among `files` (paths inside tree) to dest, with contact details masked.
    Returns {file: why} for the withheld ones and fills masks {stand-in: real}."""
    masks = {} if masks is None else masks
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    os.makedirs(dest)
    withheld = {}
    for name in files:
        src = os.path.join(tree, name)
        if os.path.islink(src) or not os.path.isfile(src):
            withheld[name] = "link"
            continue
        if os.path.getsize(src) > 5_000_000:
            withheld[name] = "too large to be hand-written code"
            continue
        with open(src, "rb") as f:
            data = f.read()
        why = why_withheld(name, data)
        if why:
            withheld[name] = why
            continue
        out = os.path.join(dest, name)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if os.path.basename(name) not in LOCKS:
            try:
                data = mask(data.decode("utf-8"), masks).encode("utf-8")
            except UnicodeDecodeError:
                withheld[name] = "not plain text"
                continue
        with open(out, "wb") as f:
            f.write(data)
    return withheld


def files_in(folder):
    out = []
    for root, dirs, names in os.walk(folder):
        dirs[:] = [d for d in dirs if d != ".git"]
        out += [os.path.relpath(os.path.join(root, n), folder) for n in names]
    return sorted(out)


class Refused(Exception):
    pass


def take_back(view, tree, original, withheld, masks):
    """Copies a builder's edits from its safe copy into the real tree. original is the list of files the copy started with."""
    here = set(files_in(view))
    for name in sorted(here):
        src, out = os.path.join(view, name), os.path.join(tree, name)
        if os.path.islink(src) or not os.path.realpath(src).startswith(os.path.realpath(view) + os.sep):
            raise Refused("%s is a link. Use a normal file." % name)
        if name in withheld:
            raise Refused("%s already exists but was withheld from you because it is private. Leave it alone." % name)
        if "node_modules" in name.split(os.sep) or ".git" in name.split(os.sep):
            raise Refused("%s must not be changed." % name)
        # A folder in the real tree may itself be a link that leads outside it.
        if not (os.path.realpath(os.path.dirname(out)) + os.sep).startswith(os.path.realpath(tree) + os.sep):
            raise Refused("%s would be written outside the project." % name)
    # Everything is acceptable, so nothing is left half-copied.
    for name in sorted(here):
        src, out = os.path.join(view, name), os.path.join(tree, name)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(src, "rb") as f:
            data = f.read()
        if os.path.basename(name) not in LOCKS:
            data = unmask(data.decode("utf-8", "surrogateescape"), masks).encode("utf-8", "surrogateescape")
        same = False
        if os.path.isfile(out):
            with open(out, "rb") as f:
                same = f.read() == data
        if not same:
            with open(out, "wb") as f:
                f.write(data)
    for name in original:
        if name not in here and os.path.isfile(os.path.join(tree, name)):
            os.remove(os.path.join(tree, name))
