"""Kaleb lexer. Produces (kind, value, line) tuples.

kinds: num str istr id kw op nl eof
"""
import re

class KalebError(Exception):
    pass

KEYWORDS = {
    'val', 'var', 'def', 'if', 'else', 'while', 'for', 'yield', 'match', 'case',
    'class', 'object', 'trait', 'extends', 'with', 'new', 'true', 'false', 'null',
    'return', 'try', 'catch', 'finally', 'throw', 'import', 'this', 'type',
}
MODIFIERS = {'override', 'private', 'protected', 'final', 'sealed', 'abstract',
             'implicit', 'lazy'}

OPS2 = [':+', '=>', '<-', '->', '::', '==', '!=', '<=', '>=', '&&', '||', '++',
        '+=', '-=', '*=', '/=']
OPS1 = '+-*/%<>!=.,;:()[]{}|@&^~'
# a newline after one of these tokens does not end the statement
CONT = {'-->', '+', '-', '*', '/', '%', '&&', '||', '==', '!=', '<', '>', '<=', '>=',
        '=', '=>', '<-', '->', '::', ',', '.', '(', '[', '{', ':', '++', '+=',
        '-=', '*=', '/=', '|', '&', '^'}
CONT_NEXT = re.compile(
    r'(?:\s|//[^\n]*(?=\n|$))*(?:\.[A-Za-z_]|-->|&&|\|\||else\b|match\b|yield\b|catch\b|finally\b)')
NUM = re.compile(r'\d+\.\d+(?:[eE][+-]?\d+)?|\d+(?:[eE][+-]?\d+)?')
IDENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
ESC = {'n': '\n', 't': '\t', 'r': '\r', '"': '"', '\\': '\\', '$': '$', "'": "'", '0': '\0'}


def _read_string(src, i, triple, interp):
    """src[i] is first char after the opening quote(s). Returns (parts, next_i)."""
    parts, buf = [], []
    n = len(src)
    close = '"""' if triple else '"'
    while True:
        if i >= n:
            raise KalebError('unterminated string')
        if src.startswith(close, i):
            if triple:
                while src.startswith('"', i + len(close)):  # """" edge
                    buf.append('"'); i += 1
            i += len(close)
            break
        c = src[i]
        if c == '\\' and not triple:
            nx = src[i + 1] if i + 1 < n else ''
            buf.append(ESC.get(nx, nx)); i += 2; continue
        if c == '\n' and not triple:
            raise KalebError('newline in string literal')
        if interp and c == '$':
            nx = src[i + 1] if i + 1 < n else ''
            if nx == '$':
                buf.append('$'); i += 2; continue
            if nx == '{':
                depth, j = 1, i + 2
                while j < n and depth:
                    if src[j] == '{': depth += 1
                    elif src[j] == '}': depth -= 1
                    j += 1
                if buf: parts.append(('lit', ''.join(buf))); buf = []
                parts.append(('expr', src[i + 2:j - 1])); i = j; continue
            m = IDENT.match(src, i + 1)
            if m:
                if buf: parts.append(('lit', ''.join(buf))); buf = []
                parts.append(('expr', m.group(0))); i = m.end(); continue
        buf.append(c); i += 1
    if buf or not parts:
        parts.append(('lit', ''.join(buf)))
    return parts, i


def tokenize(src):
    toks, stack = [], []
    i, line, n = 0, 1, len(src)

    def emit(kind, val):
        toks.append((kind, val, line))

    while i < n:
        c = src[i]
        if c == '\n':
            line += 1
            i += 1
            if stack and stack[-1] in '([':
                continue
            if toks and (toks[-1][0] == 'nl' or (toks[-1][0] == 'op' and toks[-1][1] in CONT)):
                continue
            if not toks:
                continue
            if CONT_NEXT.match(src, i):
                continue
            emit('nl', '\n')
            continue
        if c in ' \t\r':
            i += 1; continue
        if src.startswith('//', i):
            while i < n and src[i] != '\n': i += 1
            continue
        if src.startswith('/*', i):
            j = src.find('*/', i + 2)
            if j < 0: raise KalebError('unterminated comment')
            line += src.count('\n', i, j); i = j + 2; continue
        if c.isdigit():
            m = NUM.match(src, i)
            txt = m.group(0)
            emit('num', float(txt) if ('.' in txt or 'e' in txt or 'E' in txt) else int(txt))
            i = m.end()
            if i < n and src[i] in 'Ll' and not (i + 1 < n and (src[i + 1].isalnum())):
                i += 1
            continue
        if c.isalpha() or c == '_':
            m = IDENT.match(src, i)
            w = m.group(0)
            if w == 's' and src.startswith('"', m.end()):
                triple = src.startswith('"""', m.end())
                parts, i = _read_string(src, m.end() + (3 if triple else 1), triple, True)
                line += sum(p[1].count('\n') for p in parts if p[0] == 'lit')
                emit('istr', parts); continue
            i = m.end()
            if w == '_':
                emit('op', '_')
            elif w in KEYWORDS:
                emit('kw', w)
            else:
                emit('id', w)
            continue
        if c == '"':
            triple = src.startswith('"""', i)
            parts, i = _read_string(src, i + (3 if triple else 1), triple, False)
            text = parts[0][1] if parts else ''
            line += text.count('\n')
            emit('str', text); continue
        if c == "'":  # char literal -> 1-char string
            j = i + 1
            if src[j] == '\\':
                ch = ESC.get(src[j + 1], src[j + 1]); j += 2
            else:
                ch = src[j]; j += 1
            if j >= n or src[j] != "'":
                raise KalebError(f'line {line}: bad char literal')
            emit('str', ch); i = j + 1; continue
        if src.startswith('-->', i):
            emit('op', '-->'); i += 3; continue
        two = src[i:i + 2]
        if two in OPS2:
            emit('op', two); i += 2; continue
        if c in OPS1:
            if c in '([{': stack.append(c)
            elif c in ')]}' and stack: stack.pop()
            if c == ';':
                if toks and toks[-1][0] != 'nl': emit('nl', ';')
            else:
                emit('op', c)
            i += 1; continue
        raise KalebError(f'line {line}: unexpected character {c!r}')
    if toks and toks[-1][0] != 'nl':
        emit('nl', '\n')
    emit('eof', None)
    return toks
