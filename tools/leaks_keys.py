"""How the keys of many services look, and those that only show in a guide or a test how one looks.  For leaks.py."""
import re

# what may stand between a label and its key, in settings and code, also a word with which that names a value or its kind
BETWEEN = r'(?:[^\w/+]{1,12}(?i:value|default|string|str|none|type|sensitive|true)\b){0,5}(?:[^\w\n/+]{1,12}[\w.]{1,40}\()?[^A-Za-z0-9/+]{0,20}(?<![A-Za-z0-9])'
# whose, what stands in each of them, so that a text without it costs nothing, the whole, and how one looks behind a label that belongs to it.
# Where the key is only a part of that, it is the group
LOOKS: dict[str, tuple] = {
    'GitHub': (('gho_', 'ghp_', 'ghr_', 'ghs_', 'ghu_', 'github_pat_'), r'gh[pousr]_[A-Za-z0-9]{36,}|ghs_\d+_eyJ[\w.-]{40,}|github_pat_\w{60,}'),
    'GitLab': (('gl', 'GR1348941'), r'gl(?:pat|ptt|dt|rt|cbt|soat|ft|oas|imt|agent|ffct)-[\w-]{20,}|GR1348941[\w-]{20}'),
    'Bitbucket or Atlassian': (('ATATT', 'ATBB', 'ATCTT'), r'AT(?:ATT|BB|CTT)[\w=-]{28,}'),
    'Anthropic': (('sk-ant-',), r'sk-ant-[\w-]{24,}'),
    'OpenRouter': (('sk-or-',), r'sk-or-v1-[0-9a-f]{40,}'),
    'OpenAI': (('sk-',), r'sk-(?!ant-|or-)(?=[\w-]{0,200}[A-Z])(?=[\w-]{0,200}\d)[\w-]{40,}'),
    'a service whose keys start with sk-': (('sk-',), r'sk-(?:[a-z0-9]{1,8}-){0,3}(?:(?=[A-Za-z]{0,60}\d)(?=\d{0,60}[A-Za-z])[A-Za-z0-9]{20,}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})'),
    'xAI': (('xai-',), r'xai-[A-Za-z0-9]{60,}'),
    'Groq': (('gsk_',), r'gsk_[A-Za-z0-9]{40,}'),
    'Google': (('AIza', 'GOCSPX-', 'ya29.'), r'AIza[\w-]{35}|GOCSPX-[\w-]{28}|ya29\.(?:[a-z]\.)?[\w-]{60,}'),
    'Cursor': (('key_',), r'key_[0-9a-f]{64}(?![A-Za-z0-9])'),
    'Hugging Face': (('hf_', 'api_org_'), r'(?:hf|api_org)_[A-Za-z0-9]{34,}'),
    'Perplexity': (('pplx-',), r'pplx-[A-Za-z0-9]{40,}'),
    'Replicate': (('r8_',), r'r8_[A-Za-z0-9]{37}'),
    'LangSmith': (('lsv2_',), r'lsv2_(?:pt|sk)_[0-9a-f]{32}_[0-9a-f]{10}'),
    'Tavily': (('tvly-',), r'tvly-[\w-]{32,}'),
    'AWS': (('AKIA', 'ASIA', 'ABIA', 'ACCA', 'ABSK', 'ecret', 'SECRET'),
            r'(?:AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16}(?![A-Za-z0-9])|ABSK[A-Za-z0-9+/]{100,}',
            r'(?i:secret[ _-]?(?:access[ _-]?)?key)' + BETWEEN + r'((?![0-9a-f]{40})[A-Za-z0-9/+]{40}|[A-Za-z0-9+/]{54}[A-Za-z0-9+/=]=)(?![A-Za-z0-9/+=])'),  # also in base64
    'Azure': (('ccountKey', 'ccount_key', 'ccount-key', 'CCOUNT_KEY', 'torageKey', 'torage_key', 'TORAGE_KEY', 'torage_access_key', 'TORAGE_ACCESS_KEY', 'SharedAccessKey', 'Q~'), r'[\w.~]{3}\dQ~[\w.~-]{31,34}',
              r'(?i:account[_-]?key|storage[_-]?(?:access[_-]?)?key|SharedAccessKey)' + BETWEEN + '([A-Za-z0-9+/]{40,}={0,2})'),
    'Slack': (('xox', 'xapp-', 'hooks.slack.com'), r'xox[a-eoprs]-[\w%-]{20,}|xapp-\d-[\w-]{20,}|hooks\.slack\.com/(?:services|workflows|triggers)/[\w/]{30,}'),
    'Discord': (('discord', '.'), r'discord(?:app)?\.com/api/(?:v\d{1,2}/)?webhooks/\d{15,}/[\w-]{50,}|[MNO][A-Za-z0-9]{23,27}\.[\w-]{6}\.[\w-]{27,40}(?![\w-])'),
    'Telegram': ((':AA',), r'\d{8,10}:AA[\w-]{33}', r'bot(\d{8,10}:AA[\w-]{33})'),
    'npm': (('npm_',), r'npm_[A-Za-z0-9]{36}(?![A-Za-z0-9])'),
    'PyPI': (('pypi-AgE',), r'pypi-AgE[\w-]{50,}'),
    'RubyGems': (('rubygems_',), r'rubygems_[0-9a-f]{48}'),
    'crates.io': (('cio',), r'cio[A-Za-z0-9]{32}(?![A-Za-z0-9])'),
    'NuGet': (('oy2',), r'oy2[a-z0-9]{43}(?![A-Za-z0-9])'),
    'Docker': (('dckr_',), r'dckr_(?:pat|oat)_[\w-]{27,}'),
    'DigitalOcean': (('_v1_',), r'do[opr]_v1_[0-9a-f]{64}'),
    'Fly.io': (('fm1', 'fm2_', 'fo1_'), r'fo1_[\w-]{43}|fm(?:1[ar]|2)_[A-Za-z0-9+/]{100,}'),
    'Supabase': (('sbp_', 'sb_secret_'), r'sbp_[0-9a-f]{40}|sb_secret_[\w-]{30,}'),
    'PlanetScale': (('pscale_',), r'pscale_(?:tkn|pw|oauth)_[\w=.-]{32,}'),
    'Databricks': (('dapi',), r'dapi[0-9a-f]{32}'),
    'Airtable': (('pat',), r'pat[A-Za-z0-9]{14}\.[0-9a-f]{64}'),
    'Terraform': (('.atlasv1.',), r'[A-Za-z0-9]{14}\.atlasv1\.[\w=-]{60,}'),
    'Pulumi': (('pul-',), r'pul-[0-9a-f]{40}'),
    'Vault': (('hvs.', 'hvb.', 'hvr.'), r'hv[sbr]\.[\w-]{24,}'),
    'Doppler': (('dp.',), r'dp\.(?:pt|st|ct|sa|scim|audit)\.[\w.-]{40,}'),
    '1Password': (('ops_eyJ',), r'ops_eyJ[\w+/=-]{100,}'),
    'Tailscale': (('tskey-',), r'tskey-[a-z]+-[\w-]{20,}'),
    'Sentry': (('sntry',), r'sntry[us]_[\w+/=-]{40,}'),
    'Grafana': (('glsa_', 'glc_'), r'glsa_\w{32}_[0-9A-Fa-f]{8}|glc_[A-Za-z0-9+/]{32,}'),
    'New Relic': (('NRAK-',), r'NRAK-[A-Z0-9]{27}'),
    'Postman': (('PMAK-',), r'PMAK-[0-9a-f]{24}-[0-9a-f]{34}'),
    'Figma': (('figd_',), r'figd_[\w-]{38,}'),
    'Linear': (('lin_',), r'lin_(?:api|oauth)_[A-Za-z0-9]{32,}'),
    'Notion': (('ntn_', 'secret_'), r'ntn_[A-Za-z0-9]{40,}|secret_[A-Za-z0-9]{43}(?![A-Za-z0-9])'),
    'Stripe': (('_live_', '_test_', 'whsec_'), r'(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,}|whsec_[A-Za-z0-9+/]{30,}'),
    'Shopify': (('shp',), r'shp(?:at|ca|pa|ss)_[0-9a-fA-F]{32}'),
    'Twilio': (('SK',), r'SK[0-9a-f]{32}(?![A-Za-z0-9])'),
    'SendGrid': (('SG.',), r'SG\.[\w-]{20,}\.[\w-]{40,}'),
    'Mailgun or Mailchimp': (('-',), r'key-[0-9a-f]{32}(?![A-Za-z0-9])|[0-9a-f]{32}-(?:us\d{1,2}|[0-9a-f]{8}-[0-9a-f]{8})(?![A-Za-z0-9-])'),
    'Brevo': (('xkeysib-',), r'xkeysib-[0-9a-f]{64}-\w{16}'),
    'a signed token': (('.eyJ',), r'(?:eyJ(?<![\w-]eyJ)[\w-]{10,}|eyJ(?<![A-Za-z0-9]eyJ)[\w-]{10,4000})\.eyJ[\w-]{10,}\.[\w-]{20,}'),
    'a private key': (  # its lines may stand in code or in JSON, with their ends written as \\n
        ('PRIVATE KEY', 'Private-Lines:', 'AGE-SECRET-KEY-1', 'kty'),
        r'-----BEGIN (?:[A-Z0-9]+ ){0,3}PRIVATE KEY(?: BLOCK)?-----(?:(?:\s|\\[nr])*+(?:\w[\w-]*+: (?:(?!\\[nr]).)*+(?:\s|\\[nr])++)*+([A-Za-z0-9+/]{16,}+)(?!\.\.\.|\u2026)|(?:[\s"\'`#+*>|,;/.-]|\\[nr\\])*+([A-Za-z0-9+/]{40,})|[^\n]{0,20}\n[^\n]{0,20}(?<![A-Za-z0-9+/])([A-Za-z0-9+/]{40,}))'
        r'|Private-Lines: \d+\s+([A-Za-z0-9+/=]{16,})|AGE-SECRET-KEY-1[A-Z0-9]{50,}',
        r'(?<!\w)kty["\']?\s*[:=]\s*["\']?\w{2,3}(?!\w)[^{}]{0,4000}(?<!\w)d["\']?\s*[:=]\s*["\']?([\w-]{30,})|(?<!\w)d["\']?\s*[:=]\s*["\']?([\w-]{30,})[^{}]{0,4000}(?<!\w)kty(?!\w)'),
    'a password in an address': (  # a name in its place passes, but not with a password behind it for where nobody sets that name
        ('://', '@tcp('),
        r'://(?:\{\{[^{}\n]{1,80}\}\}|["\'] ?\+ ?[\w.()]{1,60} ?\+ ?["\']|[^\s/:"\'<>]|(?<=\w)\'(?=\w))*+:(?!\\*\$\$?(?:\w+(?:[:.]\w+)*@|\(|\{(?!(?:[\w.]+(?::[-=]|\|\|)|[A-Z][A-Z\d_]*-)["\']?[^\s}"\'$]))|\\*#?\{[^\s@]*\}|%\(\w+\)s@|\*+@)'
        r'(?:[^\s/@"\'<>]|(?<=\w)["\'<>](?=\w)|(?<=\|)["\']|["\'](?=\}))*+(?:@[^\s/@?,;&"\'<>]*)*@(?:[\w.-]+|\[[\da-fA-F:.]+\]|(?=[$%{<"\'`(#]))',
        r'://[^\s"\'<>]{0,300}?[?&;](?i:(?:ssl)?(?:password|passwd|pwd))=(?!\\*[$(*\[]|\\*#?\{|%(?![0-9a-fA-F]{2}))[^\s&;"\'<>]+',
        r'(?<![\w.-])[\w.-]++:(?!\$|%[a-z]@|\{)[^\s"\'<>]{1,200}@tcp\([\w.-]*')}
SIGNS = [(sign, whose) for whose, (signs, *_) in LOOKS.items() for sign in signs]
KEYS = {whose: [*map(re.compile, patterns)] for whose, (_, *patterns) in LOOKS.items()}
FOR_SHOW = re.compile(  # words that say so, the short ones only where they hardly come up by chance, and keys that the guides of their services show
    r'(?i)example|placeholder|redacted|dummy|not-?a-?real|your[-_]|(?:^.{0,40}|(?<![a-z0-9]))(?:fake|xxxx)|(?:fake|xxxx)$|abcdefgh|1234567890|0123456789abcdef'
    r'|d0phbHJYVXRuRkVNSS9LN01ERU5H|SflKxwRJSMeKKF2QT4fwpMeJf36POk6|Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50u|4eC39HqLyjWDarjtT1z|16C7e42F292c6912E77|1B4a2e77838347a7E42')
FILLED = re.compile(r'\{\{[^{}]*\}\}')  # a name that a template fills in, which may hold a colon
ADDRESS = re.compile(r'(?:://)?([^/:]*):(.*)')
SETTING = re.compile(r'://(?:[^@/?;]*@)?([\w.-]*|\[[\da-fA-F:.]+\]).*?[?&;](?i:(?:ssl)?(?:password|passwd|pwd))=([^&;]*)')
DEFAULT = re.compile(r'\$\{[\w.]+(?::?[-=]|\|\|)["\']?(.*?)["\']?\}')
HOST = re.compile(r'@(\[[\da-fA-F:.]+\]|[\w.-]*)')
NOWHERE = re.compile(r'(?i)(?:.*\.)?(?:example(?:\.(?:com|net|org|edu))?|test|invalid)\.*|sha(?:256|512)')  # names that nobody can have, and the digest of an image
NEAR = re.compile(r'(?i)(?:[\w-]+|.*\.localhost)\.*|127(?:\.\d+){3}|0\.0\.0\.0|\[::1\]|host\.docker\.internal')  # this computer, or a container beside this one
NO_WORD = re.compile(r'[\d.]+:|(?:[pgks]?server|ext|local|fork):')  # a port or a version, or how CVS connects
SAYS_SO = re.compile(r'(?i)%[a-z_]+%|\[password\]|(?:(?:my|your|the|an?|some|new|old|user|another|super)[-_.]?)*(?:password|passwd|passw0rd|pass|pwd|pw|secret|s3cr3t|token|x-oauth-basic)|(?:[a-z]+[-_])*(?:token\d{0,4}|api[-_]?key)|(?-i:(?:[A-Z]+_)+(?:PASSWORD|PASSWD|PASS|PWD|SECRET|KEY))')
USUAL = re.compile(r'(?i)(?:(?:db|dev|local|demo|user|guest|some|super|app|admin|root|postgres|mysql|mongo|redis|rabbitmq|minio|change|me|it|test|foo|bar|baz|git|my|the|a'
                   r'|password|passwd|pass|pwd|pw|secret|token|abc)(?:\d{1,3}|1234\d*)?[-_.]?)+')


def for_show(found, setting=False):
    """Whether this only shows how a key looks.  A password in an address, or in a setting behind one, does if it is a word in the place of
    one, if no such server can be, or if it is one of the usual ones on this computer.  What is too short for one counts as a word too."""
    if '://' not in found and '@tcp(' not in found:
        return bool(FOR_SHOW.search(found))
    bare = found.replace('@tcp(', '@')
    if setting:  # ?user=ann&password=
        name, (host, word) = ''.join(re.findall(r'(?i)[?&;]user(?:name)?=([^&;]*)', found)[:1]), SETTING.fullmatch(found).groups()
        places = [(word, host)]
    else:
        address = ADDRESS.fullmatch(FILLED.sub(lambda m: '-' * len(m[0]), bare))
        name, rest = bare[slice(*address.span(1))], bare[address.start(2):]
        places = [(rest[:at.start()], at[1]) for at in HOST.finditer(rest)]  # each may be the end of the password
    for word, host in places:
        word, host = DEFAULT.sub(r'\1', word), host or 'a-name'  # which the code puts there
        if not (len(word) < 6 or found[0] == ':' and not setting and NO_WORD.match(word) or FOR_SHOW.search(word) or SAYS_SO.fullmatch(word) or NOWHERE.fullmatch(host) or NEAR.fullmatch(host) and (word == name or USUAL.fullmatch(word))):
            return False
    return True


def keys(text):
    """(start, end, whose) for what looks like a key, unless it only shows how one looks."""
    for whose in dict.fromkeys([whose for sign, whose in SIGNS if sign in text]):
        for labelled, pattern in enumerate(KEYS[whose]):
            at = 0
            while found := pattern.search(text, at):
                key, at = found[found.lastindex or 0], found.end()
                if not labelled and found[0][0].isalnum() and re.search(r'[A-Za-z0-9]\Z', text[max(0, found.start() - 1):found.start()]):
                    at = found.start() + 1  # within a longer word; the key itself may start behind that
                elif len(set(key[-24:])) > 7 and not for_show(key, found[0].startswith('://') and labelled):
                    yield found.start(), found.end(), whose
