import 'package:flutter/material.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:go_router/go_router.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../data/location_repository.dart';
import '../data/location_service.dart';
import '../data/tile_config.dart';

class LocationScreen extends StatefulWidget {
  const LocationScreen({super.key, this.locationService});

  /// Injected in tests; defaults to the platform geolocator.
  final LocationService? locationService;

  @override
  State<LocationScreen> createState() => _LocationScreenState();
}

enum _PositionError {
  permissionDenied,
  permissionDeniedForever,
  serviceDisabled,
  unavailable,
  network,
  timeout,
}

class _LocationScreenState extends State<LocationScreen> {
  static const _amman = LatLng(31.9539, 35.9106);

  final MapController _mapController = MapController();
  late final LocationService _locationService;
  TileConfig? _tileConfig;

  LatLng _center = _amman;
  LatLng? _pin;
  double? _accuracyM;
  bool _locating = false;
  bool _loadingBranches = false;
  bool _branchesFailed = false;
  List<MapBranch> _branches = const [];
  List<NearbyBranch>? _nearby;
  _PositionError? _positionError;

  @override
  void initState() {
    super.initState();
    _locationService =
        widget.locationService ?? const GeolocatorLocationService();
    try {
      _tileConfig = resolveTileConfig();
    } on StateError {
      // A release build without a licensed tile provider shows an explanatory
      // panel instead of the map; "use my location" still works.
      _tileConfig = null;
    }
    _loadBranches();
  }

  @override
  void dispose() {
    _mapController.dispose();
    super.dispose();
  }

  Future<void> _loadBranches() async {
    final repository = context.read<LocationRepository>();
    setState(() {
      _loadingBranches = true;
      _branchesFailed = false;
    });
    try {
      final branches = await repository.fetchBranches();
      if (!mounted) return;
      setState(() => _branches = branches);
    } on LocationApiException {
      if (!mounted) return;
      setState(() => _branchesFailed = true);
    } finally {
      if (mounted) setState(() => _loadingBranches = false);
    }
  }

  Future<void> _useMyLocation() async {
    final repository = context.read<LocationRepository>();
    setState(() {
      _locating = true;
      _positionError = null;
    });
    try {
      final permission = await _locationService.ensurePermission();
      if (!mounted) return;
      switch (permission) {
        case LocationPermissionState.denied:
          setState(() => _positionError = _PositionError.permissionDenied);
          return;
        case LocationPermissionState.deniedForever:
          setState(
            () => _positionError = _PositionError.permissionDeniedForever,
          );
          return;
        case LocationPermissionState.serviceDisabled:
          setState(() => _positionError = _PositionError.serviceDisabled);
          return;
        case LocationPermissionState.granted:
          break;
      }
      final position = await _locationService.currentPosition();
      if (!mounted) return;
      final point = LatLng(position.latitude, position.longitude);
      setState(() {
        _pin = point;
        _center = point;
        _accuracyM = position.accuracyM;
      });
      _mapController.move(point, 15);
      await _submitProximity(repository, point);
    } on LocationServiceException catch (error) {
      if (!mounted) return;
      setState(() {
        _positionError = error.failure == LocationServiceFailure.timeout
            ? _PositionError.timeout
            : _PositionError.unavailable;
      });
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  /// Manual pin placement: the customer taps anywhere on the map, which both
  /// moves the marker and asks the backend which branches deliver there. This
  /// is the only path for a customer who refuses (or cannot use) the device
  /// location permission.
  Future<void> _choosePoint(LatLng point) async {
    final repository = context.read<LocationRepository>();
    setState(() {
      _pin = point;
      _center = point;
      _accuracyM = null;
      _nearby = null;
      _positionError = null;
    });
    _mapController.move(point, 15);
    await _submitProximity(repository, point);
  }

  Future<void> _submitProximity(
    LocationRepository repository,
    LatLng point,
  ) async {
    try {
      final nearby = await repository.submitLocation(
        latitude: point.latitude,
        longitude: point.longitude,
      );
      if (!mounted) return;
      setState(() {
        _nearby = nearby;
        _positionError = null;
      });
    } on LocationApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _nearby = null;
        _positionError = switch (error.failure) {
          LocationFailure.timeout => _PositionError.timeout,
          LocationFailure.network => _PositionError.network,
          LocationFailure.server ||
          LocationFailure.unauthorized ||
          LocationFailure.malformedResponse => _PositionError.unavailable,
        };
      });
    }
  }

  String? _errorText(AppLocalizations l10n) {
    switch (_positionError) {
      case null:
        return null;
      case _PositionError.permissionDenied:
      case _PositionError.permissionDeniedForever:
        return l10n.permissionDenied;
      case _PositionError.serviceDisabled:
        return l10n.locationServicesDisabled;
      case _PositionError.unavailable:
        return l10n.locationUnavailable;
      case _PositionError.network:
      case _PositionError.timeout:
        return l10n.authNetworkError;
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    final pin = _pin;
    final tiles = _tileConfig;
    return Scaffold(
      body: Stack(
        children: [
          if (tiles == null)
            Positioned.fill(
              child: ColoredBox(
                color: SofraColors.cream,
                child: Center(
                  child: Padding(
                    padding: const EdgeInsets.all(24),
                    child: Text(
                      l10n.tilesUnconfigured,
                      key: const Key('location-tiles-unconfigured'),
                      textAlign: TextAlign.center,
                    ),
                  ),
                ),
              ),
            )
          else
            FlutterMap(
              mapController: _mapController,
              options: MapOptions(
                initialCenter: _center,
                initialZoom: 13,
                onTap: (_, point) => _choosePoint(point),
                onPositionChanged: (pos, _) {
                  if (pos.center != _center) {
                    setState(() => _center = pos.center);
                  }
                },
              ),
              children: [
                TileLayer(
                  urlTemplate: tiles.urlTemplate,
                  userAgentPackageName: 'com.sofra.sofraClient',
                ),
                MarkerLayer(
                  markers: [
                    for (final branch in _branches)
                      Marker(
                        point: LatLng(branch.latitude, branch.longitude),
                        width: 40,
                        height: 40,
                        child: _BranchMarker(
                          branch: branch,
                          onTap: () {
                            setState(
                              () => _center = LatLng(
                                branch.latitude,
                                branch.longitude,
                              ),
                            );
                            _mapController.move(_center, 15);
                          },
                        ),
                      ),
                    if (pin != null)
                      Marker(
                        point: pin,
                        width: 56,
                        height: 56,
                        child: Container(
                          decoration: BoxDecoration(
                            color: SofraColors.danger,
                            shape: BoxShape.circle,
                            boxShadow: SofraDecorations.softShadow,
                          ),
                          child: const Icon(
                            Icons.location_on_rounded,
                            color: SofraColors.surface,
                            size: 30,
                          ),
                        ),
                      ),
                  ],
                ),
                // The provider licence requires visible attribution, so this is
                // always-on text rather than a collapsible attribution button.
                SimpleAttributionWidget(
                  alignment: Alignment.bottomLeft,
                  source: Text(
                    tiles.attribution,
                    textDirection: TextDirection.ltr,
                    style: const TextStyle(
                      fontSize: 11,
                      color: SofraColors.ink,
                      backgroundColor: SofraColors.surface,
                    ),
                  ),
                ),
              ],
            ),
          Positioned(
            top: 0,
            left: 0,
            right: 0,
            child: SafeArea(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Row(
                  children: [
                    _CircleButton(
                      icon: Icons.arrow_back_rounded,
                      onTap: () => context.go('/chat'),
                    ),
                    const Spacer(),
                    Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 16,
                        vertical: 10,
                      ),
                      decoration: SofraDecorations.glass,
                      child: Text(
                        l10n.selectLocation,
                        style: Theme.of(context).textTheme.titleMedium,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
          Positioned(
            bottom: 0,
            left: 0,
            right: 0,
            child: Container(
              padding: const EdgeInsets.fromLTRB(24, 20, 24, 24),
              decoration: BoxDecoration(
                color: SofraColors.surface,
                borderRadius: const BorderRadius.vertical(
                  top: Radius.circular(32),
                ),
                boxShadow: SofraDecorations.softShadow,
              ),
              child: SafeArea(
                top: false,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Center(
                      child: Container(
                        width: 40,
                        height: 4,
                        decoration: BoxDecoration(
                          color: SofraColors.border,
                          borderRadius: BorderRadius.circular(2),
                        ),
                      ),
                    ),
                    const SizedBox(height: 16),
                    Text(
                      '${_center.latitude.toStringAsFixed(5)}, ${_center.longitude.toStringAsFixed(5)}',
                      textDirection: TextDirection.ltr,
                      style: Theme.of(context).textTheme.bodyMedium
                          ?.copyWith(color: SofraColors.muted),
                      textAlign: TextAlign.center,
                    ),
                    if (_pin == null) ...[
                      const SizedBox(height: 6),
                      Text(
                        l10n.tapMapToChoose,
                        key: const Key('location-hint'),
                        style: Theme.of(context).textTheme.bodySmall
                            ?.copyWith(color: SofraColors.muted),
                        textAlign: TextAlign.center,
                      ),
                    ],
                    if (_loadingBranches) ...[
                      const SizedBox(height: 8),
                      const Center(
                        child: SizedBox(
                          key: Key('location-branches-loading'),
                          height: 16,
                          width: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                      ),
                    ] else if (!_branchesFailed && _branches.isEmpty) ...[
                      const SizedBox(height: 8),
                      Text(
                        l10n.noBranchesOnMap,
                        key: const Key('location-branches-empty'),
                        style: Theme.of(context).textTheme.bodySmall
                            ?.copyWith(color: SofraColors.muted),
                        textAlign: TextAlign.center,
                      ),
                    ],
                    if (_accuracyM != null) ...[
                      const SizedBox(height: 4),
                      Center(
                        child: Container(
                          key: const Key('location-accuracy'),
                          padding: const EdgeInsets.symmetric(
                            horizontal: 10,
                            vertical: 3,
                          ),
                          decoration: BoxDecoration(
                            color: SofraColors.surfaceAlt,
                            borderRadius: BorderRadius.circular(10),
                          ),
                          child: Text(
                            '±${_accuracyM!.round()} m',
                            textDirection: TextDirection.ltr,
                            style: Theme.of(context).textTheme.bodySmall
                                ?.copyWith(color: SofraColors.muted),
                          ),
                        ),
                      ),
                    ],
                    if (_nearby != null) ...[
                      const SizedBox(height: 8),
                      Text(
                        (_nearby!.isEmpty)
                            ? l10n.locationNoBranches
                            : l10n.nearbyBranches(_nearby!.length),
                        key: const Key('location-nearby'),
                        style: Theme.of(context).textTheme.bodySmall?.copyWith(
                          color: SofraColors.forest,
                          fontWeight: FontWeight.w600,
                        ),
                        textAlign: TextAlign.center,
                      ),
                    ],
                    if (_branchesFailed) ...[
                      const SizedBox(height: 8),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Text(
                            l10n.offlineState,
                            style: const TextStyle(color: SofraColors.danger),
                          ),
                          TextButton(
                            onPressed: _loadingBranches ? null : _loadBranches,
                            child: Text(l10n.retry),
                          ),
                        ],
                      ),
                    ],
                    if (_errorText(l10n) != null) ...[
                      const SizedBox(height: 8),
                      Text(
                        _errorText(l10n)!,
                        key: const Key('location-error'),
                        style: const TextStyle(color: SofraColors.danger),
                        textAlign: TextAlign.center,
                      ),
                    ],
                    const SizedBox(height: 16),
                    FilledButton.icon(
                      onPressed: _locating ? null : _useMyLocation,
                      icon: _locating
                          ? const SizedBox(
                              height: 18,
                              width: 18,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                color: SofraColors.surface,
                              ),
                            )
                          : const Icon(Icons.my_location_rounded),
                      label: Text(
                        _locating ? l10n.locationSearching : l10n.useMyLocation,
                      ),
                    ),
                    const SizedBox(height: 10),
                    OutlinedButton(
                      onPressed: () => context.go('/chat'),
                      child: Text(l10n.done),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _BranchMarker extends StatelessWidget {
  const _BranchMarker({required this.branch, required this.onTap});

  final MapBranch branch;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Tooltip(
        message: branch.name,
        child: Container(
          decoration: BoxDecoration(
            color: SofraColors.forest,
            shape: BoxShape.circle,
            boxShadow: SofraDecorations.softShadow,
          ),
          child: const Icon(
            Icons.restaurant_rounded,
            color: SofraColors.surface,
            size: 20,
          ),
        ),
      ),
    );
  }
}

class _CircleButton extends StatelessWidget {
  const _CircleButton({required this.icon, required this.onTap});
  final IconData icon;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      child: Container(
        width: 44,
        height: 44,
        decoration: BoxDecoration(
          color: SofraColors.surface,
          shape: BoxShape.circle,
          boxShadow: SofraDecorations.softShadow,
        ),
        child: Icon(icon, color: SofraColors.ink),
      ),
    );
  }
}
