import 'dart:async';

import 'package:flutter/material.dart';

import '../../../core/api_client.dart';
import '../../../core/sofra_map.dart';
import '../data/address_search.dart';
import '../data/delivery_location.dart';
import '../data/location_source.dart';

/// Dark, map-first delivery point picker. Coordinates come only from a
/// confirmed map tap, a server geocoding suggestion, or a device GPS fix.
class DeliveryLocationPickerSheet extends StatefulWidget {
  const DeliveryLocationPickerSheet({
    super.key,
    required this.store,
    required this.onSaved,
    this.initialLocation,
    this.locationSource,
    this.useTestLocation = false,
    this.addressSearch,
  });

  final DeliveryLocationStore store;
  final void Function(SavedDeliveryLocation location) onSaved;
  final SavedDeliveryLocation? initialLocation;
  final LocationSource? locationSource;
  final bool useTestLocation;
  final AddressSearchRepository? addressSearch;

  @override
  State<DeliveryLocationPickerSheet> createState() =>
      _DeliveryLocationPickerSheetState();
}

class _DeliveryLocationPickerSheetState
    extends State<DeliveryLocationPickerSheet> {
  final _address = TextEditingController();
  final _search = TextEditingController();
  final _mapKey = GlobalKey<SofraMapState>();
  static const double _pitch3d = 55;
  static const double _fallbackLat = 32.0728;
  static const double _fallbackLon = 36.0880;

  double _pitch = _pitch3d;
  double _lat = _fallbackLat;
  double _lon = _fallbackLon;
  bool _busy = false;
  bool _searchBusy = false;
  String? _error;
  String? _searchError;
  LocationFailureKind? _errorKind;
  double? _accuracyM;
  List<AddressSuggestion> _suggestions = const [];
  int _searchToken = 0;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialLocation;
    _lat = initial?.latitude ?? _fallbackLat;
    _lon = initial?.longitude ?? _fallbackLon;
    _address.text = initial?.address ?? '';
  }

  @override
  void dispose() {
    _address.dispose();
    _search.dispose();
    super.dispose();
  }

  Future<void> _runSearch() async {
    final repo = widget.addressSearch;
    final query = _search.text.trim();
    if (repo == null || _searchBusy || query.length < 3) return;
    final token = ++_searchToken;
    setState(() {
      _searchBusy = true;
      _searchError = null;
    });
    try {
      final results = await repo.search(query);
      if (!mounted || token != _searchToken) return;
      setState(() {
        _suggestions = results;
        if (results.isEmpty) {
          _searchError = 'لا توجد نتائج مطابقة. جرّب اسم حي أو شارع أو حدّد الموقع على الخريطة.';
        }
      });
    } on ApiException catch (error) {
      if (!mounted || token != _searchToken) return;
      debugPrint('[GeocodeSearch] query="$query" failure=${error.failure} status=${error.statusCode} detail=${error.detail}');
      setState(() {
        _suggestions = const [];
        _searchError = switch (error.failure) {
          ApiFailure.connection => 'تعذّر الاتصال بخدمة البحث. تحقق من الشبكة أو حدّد الموقع على الخريطة.',
          ApiFailure.timeout => 'انتهت مهلة البحث. حاول مجدداً أو حدّد الموقع على الخريطة.',
          ApiFailure.unauthorized => 'انتهت جلسة الدخول. سجّل الدخول مجدداً ثم ابحث.',
          ApiFailure.malformedResponse => 'وصلت رداً غير متوقع من خدمة البحث. حدّد الموقع على الخريطة.',
          ApiFailure.http when error.statusCode == 503 => 'خدمة البحث مضغوطة الآن. انتظر قليلاً أو حدّد الموقع على الخريطة.',
          ApiFailure.http when error.statusCode == 502 => 'تعذّر جلب نتائج البحث. حدّد الموقع على الخريطة.',
          _ => 'تعذّر البحث الآن (رمز ${error.statusCode ?? 'غير معروف'}). حدّد الموقع على الخريطة.',
        };
      });
    } catch (_) {
      if (!mounted || token != _searchToken) return;
      setState(() {
        _suggestions = const [];
        _searchError = 'تعذّر البحث الآن. حدّد الموقع على الخريطة.';
      });
    } finally {
      if (mounted && token == _searchToken) setState(() => _searchBusy = false);
    }
  }

  void _pickSuggestion(AddressSuggestion suggestion) {
    _moveTo(suggestion.latitude, suggestion.longitude);
    setState(() {
      _address.text = suggestion.displayName;
      _suggestions = const [];
      _searchError = null;
    });
    unawaited(
      _mapKey.currentState?.flyTo(
        suggestion.latitude,
        suggestion.longitude,
        zoom: 17,
        pitch: _pitch,
      ),
    );
  }

  void _togglePitch() {
    final next = _pitch > 0 ? 0.0 : _pitch3d;
    setState(() => _pitch = next);
    unawaited(_mapKey.currentState?.animatePitch(next) ?? Future.value());
  }

  Future<void> _reverseForPoint(double latitude, double longitude) async {
    final repo = widget.addressSearch;
    if (repo == null) return;
    try {
      final found = await repo.reverse(latitude, longitude);
      if (!mounted || found == null) return;
      if (_address.text.trim().isEmpty) {
        setState(() => _address.text = found.displayName);
      }
    } catch (_) {
      // Coordinates are already set by the tap; reverse is best-effort.
    }
  }

  void _moveTo(double lat, double lon) {
    setState(() {
      _lat = clampLatitude(lat);
      _lon = clampLongitude(lon);
      _error = null;
      _errorKind = null;
    });
  }

  void _onMapTap(double lat, double lon) {
    _moveTo(lat, lon);
    unawaited(_reverseForPoint(_lat, _lon));
  }

  LocationPlatform get _platform {
    final source = widget.locationSource;
    return source is DeviceLocationSource
        ? source.platform
        : const GeolocatorLocationPlatform();
  }

  Future<void> _openSettings() async {
    try {
      if (_errorKind == LocationFailureKind.permissionBlocked) {
        await _platform.openAppSettings();
      } else {
        await _platform.openLocationSettings();
      }
    } catch (_) {
      if (mounted) {
        setState(
          () =>
              _error = 'تعذّر فتح الإعدادات. افتحها يدوياً من إعدادات الجهاز.',
        );
      }
    }
  }

  Future<void> _useDeviceGps() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
      _errorKind = null;
    });
    try {
      final source = widget.locationSource ?? const DeviceLocationSource();
      final fix = await source.current();
      if (!mounted) return;
      _moveTo(fix.latitude, fix.longitude);
      setState(() => _accuracyM = fix.accuracyM);
      unawaited(
        _mapKey.currentState?.flyTo(
          fix.latitude,
          fix.longitude,
          zoom: 17,
          pitch: _pitch,
        ),
      );
      if (_address.text.trim().isEmpty) {
        setState(() => _address.text = 'موقعي الحالي');
      }
    } on LocationUnavailableException catch (error) {
      if (mounted) {
        setState(() {
          _error = error.message;
          _errorKind = error.kind;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _error = 'تعذّر تحديد موقعك الآن. حاول مجدداً.';
          _errorKind = LocationFailureKind.unknown;
        });
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _save() async {
    if (_busy) return;
    if (!isValidDeliveryAddress(_address.text)) {
      setState(() => _error = 'أدخل عنوان توصيل واضح (5 أحرف على الأقل).');
      return;
    }
    if (!isValidPoint(_lat, _lon)) {
      setState(() => _error = 'اختر موقعاً صالحاً على الخريطة.');
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final location = SavedDeliveryLocation(
      address: _address.text.trim(),
      latitude: _lat,
      longitude: _lon,
      savedAt: DateTime.now().toUtc(),
    );
    try {
      await widget.store.save(location);
      if (!mounted) return;
      widget.onSaved(location);
      Navigator.of(context).pop(location);
    } catch (_) {
      if (mounted) {
        setState(() => _error = 'تعذّر حفظ العنوان على الجهاز. حاول مجدداً.');
      }
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
        final source = widget.locationSource;
    final disclose =
        widget.useTestLocation || (source != null && !source.isDeviceLocation);
    final bottomInset = MediaQuery.viewInsetsOf(context).bottom;
    return Container(
      decoration: const BoxDecoration(
        color: Color(0xFF15181D),
        borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
      ),
      child: SafeArea(
        top: false,
        child: Padding(
          padding: EdgeInsets.fromLTRB(16, 8, 16, 16 + bottomInset),
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Center(
                  child: Container(
                    width: 42,
                    height: 4,
                    decoration: BoxDecoration(
                      color: const Color(0x55D6A85F),
                      borderRadius: BorderRadius.circular(99),
                    ),
                  ),
                ),
                const SizedBox(height: 14),
                Row(
                  children: [
                    const Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'موقع التوصيل',
                            style: TextStyle(
                              color: SofraMapTheme.textWarm,
                              fontSize: 20,
                              fontWeight: FontWeight.w800,
                            ),
                          ),
                          SizedBox(height: 4),
                          Text(
                            'ابحث عن العنوان أو حرّك الدبوس على الخريطة.',
                            style: TextStyle(
                              color: SofraMapTheme.textMuted,
                              fontSize: 12,
                            ),
                          ),
                        ],
                      ),
                    ),
                    _MapControlButton(
                      icon: _pitch > 0
                          ? Icons.map_outlined
                          : Icons.view_in_ar_outlined,
                      label: _pitch > 0 ? 'علوي' : '3D',
                      onTap: _togglePitch,
                      active: _pitch > 0,
                    ),
                  ],
                ),
                const SizedBox(height: 12),
                if (widget.addressSearch != null) ...[
                  _DarkField(
                    controller: _search,
                    hint: 'ابحث عن حي أو شارع (عربي أو English)',
                    icon: Icons.search,
                    trailing: _searchBusy
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(
                              strokeWidth: 2,
                              color: SofraMapTheme.routeGold,
                            ),
                          )
                        : IconButton(
                            tooltip: 'بحث',
                            onPressed: _searchBusy ? null : _runSearch,
                            icon: const Icon(
                              Icons.arrow_forward_rounded,
                              color: SofraMapTheme.routeGold,
                              size: 20,
                            ),
                          ),
                    onSubmitted: (_) => _runSearch(),
                  ),
                  if (_searchError != null)
                    Padding(
                      padding: const EdgeInsets.only(top: 8),
                      child: Text(
                        _searchError!,
                        style: const TextStyle(
                          color: Color(0xFFE8B06A),
                          fontSize: 12,
                        ),
                      ),
                    ),
                  if (_suggestions.isNotEmpty)
                    Container(
                      margin: const EdgeInsets.only(top: 8),
                      decoration: BoxDecoration(
                        color: const Color(0xFF1D2128),
                        borderRadius: BorderRadius.circular(14),
                        border: Border.all(color: const Color(0x33D6A85F)),
                      ),
                      child: Column(
                        children: [
                          for (int i = 0; i < _suggestions.length; i++) ...[
                            ListTile(
                              dense: true,
                              leading: const Icon(
                                Icons.place_outlined,
                                size: 18,
                                color: SofraMapTheme.routeGold,
                              ),
                              title: Text(
                                _suggestions[i].displayName,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: const TextStyle(
                                  color: SofraMapTheme.textWarm,
                                  fontSize: 12,
                                ),
                              ),
                              onTap: () => _pickSuggestion(_suggestions[i]),
                            ),
                            if (i != _suggestions.length - 1)
                              const Divider(
                                height: 1,
                                color: Color(0x22D6A85F),
                              ),
                          ],
                        ],
                      ),
                    ),
                  const SizedBox(height: 10),
                ],
                ClipRRect(
                  borderRadius: BorderRadius.circular(20),
                  child: SizedBox(
                    height: 320,
                    child: Stack(
                      children: [
                        SofraMap(
                          key: _mapKey,
                          centerLat: _lat,
                          centerLon: _lon,
                          zoom: 16,
                          pitch: _pitch,
                          onTapPoint: _onMapTap,
                          markers: [
                            (
                              _lat,
                              _lon,
                              Icons.location_pin,
                              SofraMapTheme.routeGold,
                              'موقع التوصيل',
                            ),
                          ],
                        ),
                        PositionedDirectional(
                          start: 10,
                          top: 10,
                          child: Container(
                            padding: const EdgeInsets.symmetric(
                              horizontal: 10,
                              vertical: 6,
                            ),
                            decoration: BoxDecoration(
                              color: SofraMapTheme.cardDark,
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: Text(
                              _pitch > 0 ? 'عرض ثلاثي الأبعاد' : 'عرض علوي',
                              style: const TextStyle(
                                color: SofraMapTheme.textWarm,
                                fontSize: 11,
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 10),
                DeliveryInfoCard(
                  collapsedHeight: 220,
                  children: [
                    _InfoRow(
                      icon: Icons.pin_drop_outlined,
                      label: 'الإحداثيات',
                      value: formatCoordinates(_lat, _lon),
                    ),
                    if (_accuracyM != null)
                      _InfoRow(
                        icon: Icons.gps_fixed,
                        label: 'دقة GPS',
                        value: '±${_accuracyM!.round()} م (من الجهاز)',
                      ),
                    const SizedBox(height: 8),
                    _DarkField(
                      controller: _address,
                      hint: 'اكتب العنوان (المنطقة، الشارع، علامة قريبة)',
                      icon: Icons.home_outlined,
                      minLines: 1,
                      maxLines: 2,
                    ),
                    if (disclose) ...[
                      const SizedBox(height: 8),
                      const Text(
                        'تنبيه: موقع الاختبار مضبوط يدوياً وليس GPS حقيقي.',
                        style: TextStyle(
                          fontSize: 11,
                          fontWeight: FontWeight.w700,
                          color: Color(0xFFE8B06A),
                        ),
                      ),
                    ],
                    if (_error != null) ...[
                      const SizedBox(height: 8),
                      Text(
                        _error!,
                        style: const TextStyle(
                          color: Color(0xFFFF8A80),
                          fontSize: 12,
                        ),
                      ),
                      if (_errorKind == LocationFailureKind.permissionBlocked ||
                          _errorKind == LocationFailureKind.serviceDisabled)
                        Align(
                          alignment: AlignmentDirectional.centerStart,
                          child: TextButton.icon(
                            onPressed: _busy ? null : _openSettings,
                            icon: const Icon(
                              Icons.settings_outlined,
                              size: 16,
                              color: SofraMapTheme.routeGold,
                            ),
                            label: Text(
                              _errorKind ==
                                      LocationFailureKind.permissionBlocked
                                  ? 'فتح إعدادات التطبيق'
                                  : 'فتح إعدادات الموقع',
                              style: const TextStyle(
                                color: SofraMapTheme.routeGold,
                              ),
                            ),
                          ),
                        ),
                    ],
                  ],
                ),
                const SizedBox(height: 6),
                const Text(
                  SofraMapTheme.attribution,
                  textAlign: TextAlign.center,
                  style: TextStyle(fontSize: 9, color: SofraMapTheme.textMuted),
                ),
                const SizedBox(height: 12),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton.icon(
                        style: OutlinedButton.styleFrom(
                          foregroundColor: SofraMapTheme.textWarm,
                          side: const BorderSide(color: Color(0x55D6A85F)),
                          padding: const EdgeInsets.symmetric(vertical: 14),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                        ),
                        onPressed: _busy ? null : _useDeviceGps,
                        icon: _busy
                            ? const SizedBox(
                                width: 16,
                                height: 16,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: SofraMapTheme.routeGold,
                                ),
                              )
                            : const Icon(Icons.my_location, size: 18),
                        label: const Text('موقعي الحالي'),
                      ),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: FilledButton.icon(
                        style: FilledButton.styleFrom(
                          backgroundColor: SofraMapTheme.routeGold,
                          foregroundColor: const Color(0xFF111318),
                          padding: const EdgeInsets.symmetric(vertical: 14),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                        ),
                        onPressed: _busy ? null : _save,
                        icon: const Icon(Icons.check_circle_outline, size: 18),
                        label: const Text(
                          'تأكيد الموقع',
                          style: TextStyle(fontWeight: FontWeight.w800),
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _DarkField extends StatelessWidget {
  const _DarkField({
    required this.controller,
    required this.hint,
    required this.icon,
    this.trailing,
    this.onSubmitted,
    this.minLines = 1,
    this.maxLines = 1,
  });
  final TextEditingController controller;
  final String hint;
  final IconData icon;
  final Widget? trailing;
  final ValueChanged<String>? onSubmitted;
  final int minLines;
  final int maxLines;

  @override
  Widget build(BuildContext context) {
    return TextField(
      controller: controller,
      minLines: minLines,
      maxLines: maxLines,
      onSubmitted: onSubmitted,
      style: const TextStyle(color: SofraMapTheme.textWarm, fontSize: 13),
      cursorColor: SofraMapTheme.routeGold,
      decoration: InputDecoration(
        hintText: hint,
        hintStyle: const TextStyle(color: Color(0x99B9BDC7), fontSize: 12),
        prefixIcon: Icon(icon, color: SofraMapTheme.routeGold, size: 20),
        suffixIcon: trailing,
        filled: true,
        fillColor: const Color(0xFF1D2128),
        isDense: true,
        contentPadding: const EdgeInsets.symmetric(
          horizontal: 12,
          vertical: 12,
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: Color(0x33D6A85F)),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(14),
          borderSide: const BorderSide(color: SofraMapTheme.routeGold),
        ),
      ),
    );
  }
}

class _InfoRow extends StatelessWidget {
  const _InfoRow({
    required this.icon,
    required this.label,
    required this.value,
  });
  final IconData icon;
  final String label;
  final String value;
  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(
        children: [
          Icon(icon, size: 15, color: SofraMapTheme.routeGold),
          const SizedBox(width: 8),
          Text(
            '$label: ',
            style: const TextStyle(
              color: SofraMapTheme.textMuted,
              fontSize: 12,
            ),
          ),
          Expanded(
            child: Text(
              value,
              textDirection: TextDirection.ltr,
              style: const TextStyle(
                color: SofraMapTheme.textWarm,
                fontSize: 12,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _MapControlButton extends StatelessWidget {
  const _MapControlButton({
    required this.icon,
    required this.label,
    required this.onTap,
    this.active = false,
  });
  final IconData icon;
  final String label;
  final VoidCallback onTap;
  final bool active;
  @override
  Widget build(BuildContext context) {
    return Material(
      color: active ? const Color(0x33D6A85F) : const Color(0xFF1D2128),
      borderRadius: BorderRadius.circular(12),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, size: 16, color: SofraMapTheme.routeGold),
              const SizedBox(width: 6),
              Text(
                label,
                style: const TextStyle(
                  color: SofraMapTheme.textWarm,
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
