import type { WirePath } from './resource-editor';

export type JsonIssue = { message: string; wirePath?: WirePath; offset?: number };

export function jsonPath(path: WirePath): string {
  return path.reduce<string>((label, part) => {
    if (typeof part === 'number') return `${label}[${part}]`;
    if (!/^[\w$-]+$/.test(part)) return `${label}[${JSON.stringify(part)}]`;
    return label ? `${label}.${part}` : part;
  }, '') || 'Record';
}

export function jsonPosition(source: string, offset: number) {
  const lines = source.slice(0, offset).split('\n');
  return { line: lines.length, column: lines.at(-1)!.length + 1 };
}

export function jsonSyntaxIssue(source: string, error: SyntaxError): JsonIssue {
  const location = error.message.match(/\bline (\d+) column (\d+)\b/i);
  const position = error.message.match(/\bposition (\d+)\b/i);
  let offset: number | undefined;
  if (location) {
    const lines = source.split('\n');
    offset = lines.slice(0, Number(location[1]) - 1).reduce((sum, line) => sum + line.length + 1, 0)
      + Number(location[2]) - 1;
  } else if (position) {
    offset = Number(position[1]);
  } else if (/end of (json|input)|unterminated/i.test(error.message)) {
    offset = source.length;
  }
  const reason = error.message.replace(/^JSON\.parse:\s*/i, '')
    .replace(/ at line \d+ column \d+.*$/i, '').replace(/ (?:at )?position \d+.*$/i, '')
    .replace(/[.!]$/, '');
  return { message: `The JSON is incomplete or invalid. ${reason}.`,
    offset: offset === undefined ? undefined : Math.min(offset, source.length) };
}

/** Locate a value in parsed JSON, falling back to its parent for missing fields. */
export function jsonValueRange(source: string, wanted: WirePath): [number, number] | undefined {
  const token = /"(?:[^"\\]|\\.)*"|[{}\[\]:,]|[^\s{}\[\]:,]+/gy;
  const whitespace = /\s*/y;
  function next() {
    whitespace.lastIndex = token.lastIndex;
    whitespace.exec(source);
    token.lastIndex = whitespace.lastIndex;
    return token.exec(source);
  }
  let range: [number, number] | undefined;
  let depth = -1;
  function visit(value: RegExpExecArray, path: WirePath) {
    const matches = path.length <= wanted.length && path.every((part, index) => part === wanted[index]);
    if (matches && path.length >= depth) {
      range = [value.index, token.lastIndex];
      depth = path.length;
    }
    const kind = value[0];
    if (kind === '{') {
      for (let key = next(); key && key[0] !== '}'; key = next()) {
        if (key[0] === ',') continue;
        next(); // colon
        const child = next();
        if (child) visit(child, [...path, JSON.parse(key[0])]);
      }
    } else if (kind === '[') {
      let index = 0;
      for (let child = next(); child && child[0] !== ']'; child = next()) {
        if (child[0] !== ',') visit(child, [...path, index++]);
      }
    }
    if (matches && path.length === wanted.length) range = [value.index, token.lastIndex];
  }
  const root = next();
  if (root) visit(root, []);
  return range;
}
