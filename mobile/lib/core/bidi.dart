/// Bi-directional text helpers for an Arabic (RTL) interface.
///
/// Numbers, currency codes and Latin identifiers are left-to-right runs inside
/// a right-to-left paragraph. Without an explicit isolate the renderer can move
/// a trailing currency or unit to the wrong side ("2.750 د.أ" becoming
/// "د.أ 2.750"), so every number that is composed into an Arabic sentence is
/// wrapped in a Left-to-Right Isolate (U+2066 … U+2069).
library;

const String _lri = '\u2066';
const String _pdi = '\u2069';

/// Wraps [value] in a left-to-right isolate so its characters keep their order
/// inside an RTL paragraph.
String isolateLtr(String value) => value.isEmpty ? value : '$_lri$value$_pdi';

/// The display label for a currency code, matching the rest of the app.
String currencyLabel(String? currency) {
  final code = (currency ?? '').trim().toUpperCase();
  return code.isEmpty || code == 'JOD' ? 'د.أ' : code;
}

/// A money amount for display. JOD amounts are shown at the product's
/// two-decimal precision (the server serializes at 3dp); other currencies
/// keep the server string untouched.
String amountText(String amount, {String? currency}) {
  final code = (currency ?? '').trim().toUpperCase();
  final parsed = double.tryParse(amount);
  final display = (code.isEmpty || code == 'JOD') && parsed != null
      ? parsed.toStringAsFixed(2)
      : amount;
  return '${isolateLtr(display)} ${currencyLabel(currency)}';
}

/// A distance in metres, formatted the way the driver screen reads it.
String distanceText(int metres) {
  final safe = metres < 0 ? 0 : metres;
  if (safe < 1000) return '${isolateLtr('$safe')} م';
  return '${isolateLtr((safe / 1000).toStringAsFixed(1))} كم';
}

/// A whole number of minutes.
String minutesText(int minutes) => '${isolateLtr('$minutes')} د';

/// An item count ("3 أصناف" with the digit kept LTR).
String countText(int count, String label) => '${isolateLtr('$count')} $label';
