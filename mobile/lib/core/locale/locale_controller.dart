import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

class LocaleController extends ChangeNotifier {
  LocaleController([this._prefs]);

  static const _key = 'sofra_locale';
  final SharedPreferences? _prefs;

  Locale _locale = const Locale('ar');
  Locale get locale => _locale;

  bool get isRtl => _locale.languageCode == 'ar';

  static Future<LocaleController> create() async {
    final prefs = await SharedPreferences.getInstance();
    final controller = LocaleController(prefs);
    final saved = prefs.getString(_key);
    if (saved != null && saved.isNotEmpty) {
      controller._locale = Locale(saved);
    }
    return controller;
  }

  Future<void> setLocale(Locale locale) async {
    if (_locale == locale) return;
    _locale = locale;
    await _prefs?.setString(_key, locale.languageCode);
    notifyListeners();
  }

  TextDirection get textDirection =>
      isRtl ? TextDirection.rtl : TextDirection.ltr;
}