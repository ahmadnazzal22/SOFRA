/// Presentation-only clean-up for catalogue strings.
///
/// The API stores operator-authored text that occasionally contains light
/// Markdown (for example `**2.37 دينار أردني**`) or a trailing `---` rule.
/// Those markers are meaningful in the source document but not in a mobile
/// card, so they are removed **at render time only**: the raw values on
/// [CatalogSearchResult] are never rewritten, which keeps any future order
/// submission or analytics payload identical to what the backend returned.
library;

final RegExp _zeroWidth = RegExp('[\u200B-\u200F\u2060\uFEFF]');
final RegExp _tatweel = RegExp('\u0640');
final RegExp _arabicDigits = RegExp('[\u0660-\u0669\u06F0-\u06F9]');
final RegExp _heading = RegExp(r'^\s{0,3}#{1,6}\s*');
final RegExp _listOrQuoteMarker = RegExp(r'^\s{0,3}(?:[-*+]\s+|\d+[.)]\s+|>\s?)');
final RegExp _horizontalRule = RegExp(r'^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$');
// Separators also occur at the end of a description line, e.g. "… كيتشب. ---".
final RegExp _inlineRule = RegExp(r'(?<!\S)[-*_]{3,}(?!\S)');
final RegExp _emphasisPairs = RegExp(r'\*\*|__|~~|`+');
final RegExp _spaces = RegExp(r'\s+');

/// Returns a display-safe copy of [raw] (empty string for null).
///
/// Rules, in order: drop zero-width/bidi marks and tatweel, fold Arabic-Indic
/// digits to ASCII, remove whole-line horizontal rules, strip heading/list/
/// quote markers at line starts, remove emphasis and code markers, then
/// collapse whitespace. Malformed input (a lone `**`, an empty value, a
/// description made only of markers) degrades to clean text or an empty string
/// instead of throwing.
String normalizeCatalogText(String? raw) {
  if (raw == null) return '';
  var text = raw.replaceAll(_zeroWidth, '').replaceAll(_tatweel, '');
  text = text.replaceAllMapped(_arabicDigits, (match) {
    final code = match[0]!.codeUnitAt(0);
    // U+0660..U+0669 (Arabic-Indic) and U+06F0..U+06F9 (Extended).
    final offset = code >= 0x06F0 ? code - 0x06F0 : code - 0x0660;
    return offset.toString();
  });

  final kept = <String>[];
  for (final line in text.split('\n')) {
    if (_horizontalRule.hasMatch(line)) continue;
    var cleaned = line.replaceFirst(_heading, '');
    cleaned = cleaned.replaceFirst(_listOrQuoteMarker, '');
    cleaned = cleaned.replaceAll(_inlineRule, ' ');
    cleaned = cleaned.replaceAll(_emphasisPairs, '');
    cleaned = cleaned.replaceAll('*', '');
    kept.add(cleaned);
  }

  return kept.join(' ').replaceAll(_spaces, ' ').trim();
}
