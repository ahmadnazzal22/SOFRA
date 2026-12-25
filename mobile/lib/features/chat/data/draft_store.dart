import 'dart:convert';

import 'package:shared_preferences/shared_preferences.dart';

import '../models/catalog_search_result.dart';
import '../models/chat_entry.dart';

/// Durable home for the customer's draft order.
///
/// The draft is a handful of lines with no queries and no relations, so the
/// first-party `shared_preferences` plugin (already used for the locale) is the
/// right size: `drift` would add SQLite plus code generation for data that is
/// serialised as one small JSON document.
abstract class DraftStore {
  Future<List<DraftOrderLine>> load();

  Future<void> save(List<DraftOrderLine> lines);

  Future<void> clear();
}

/// Stores the draft as one versioned JSON document under a single key.
///
/// Only data that came from the backend is written (raw item fields plus the
/// quantity), so recovery never invents catalogue content. Anything that no
/// longer parses — an older schema, a truncated write, a hand-edited value — is
/// discarded and the store starts empty instead of throwing at startup.
class SharedPreferencesDraftStore implements DraftStore {
  SharedPreferencesDraftStore([this._prefs]);

  static const storageKey = 'sofra_draft_v1';
  static const _schemaVersion = 1;

  final SharedPreferences? _prefs;

  Future<SharedPreferences> _prefsInstance() async =>
      _prefs ?? await SharedPreferences.getInstance();

  @override
  Future<List<DraftOrderLine>> load() async {
    final prefs = await _prefsInstance();
    final raw = prefs.getString(storageKey);
    if (raw == null || raw.isEmpty) return const [];

    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic>) {
        return await _discard(prefs);
      }
      if (decoded['version'] != _schemaVersion) {
        return await _discard(prefs);
      }
      final rawLines = decoded['lines'];
      if (rawLines is! List) return await _discard(prefs);

      final lines = <DraftOrderLine>[];
      for (final entry in rawLines) {
        final line = _decodeLine(entry);
        if (line != null) lines.add(line);
      }
      // A payload that survived the schema check but lost every line is no
      // better than an empty draft; drop it so the next save is clean.
      if (lines.isEmpty) return await _discard(prefs);
      return lines;
    } on FormatException {
      return _discard(prefs);
    } on TypeError {
      return _discard(prefs);
    }
  }

  @override
  Future<void> save(List<DraftOrderLine> lines) async {
    final prefs = await _prefsInstance();
    if (lines.isEmpty) {
      await prefs.remove(storageKey);
      return;
    }
    final payload = <String, dynamic>{
      'version': _schemaVersion,
      'lines': [
        for (final line in lines)
          <String, dynamic>{
            'quantity': line.quantity,
            'item': line.item.toJson(),
          },
      ],
    };
    await prefs.setString(storageKey, jsonEncode(payload));
  }

  @override
  Future<void> clear() async {
    final prefs = await _prefsInstance();
    await prefs.remove(storageKey);
  }

  DraftOrderLine? _decodeLine(Object? entry) {
    if (entry is! Map<String, dynamic>) return null;
    final quantity = entry['quantity'];
    if (quantity is! int || quantity <= 0) return null;
    final item = entry['item'];
    if (item is! Map<String, dynamic>) return null;
    try {
      return DraftOrderLine(
        item: CatalogSearchResult.fromJson(item),
        quantity: quantity,
      );
    } on FormatException {
      return null;
    } on TypeError {
      return null;
    }
  }

  Future<List<DraftOrderLine>> _discard(SharedPreferences prefs) async {
    await prefs.remove(storageKey);
    return const [];
  }
}
