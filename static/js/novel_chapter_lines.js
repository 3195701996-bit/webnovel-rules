// Match canonical source offsets in engine.novel_locations.
function trimChapterLine(line) {
  return line.replace(/^[\p{White_Space}\u001c-\u001f]+|[\p{White_Space}\u001c-\u001f]+$/gu, '');
}
function readableLines(ch) {
  const lines = ch.content.split('\n').map(trimChapterLine).filter(Boolean);
  const norm = s => String(s || '').replace(/^\d+[、.\s]*/, '').replace(/\s+/g, '').trim();
  const skip = ch.skip_title ?? (lines[0] === ch.name ||
    (norm(lines[0]).length > 2 && norm(lines[0]) === norm(ch.name)));
  return skip ? lines.slice(1) : lines;
}
