import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_map/flutter_map.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:latlong2/latlong.dart';
import 'package:provider/provider.dart';

import 'package:sofra_client/features/location/data/location_repository.dart';
import 'package:sofra_client/features/location/data/location_service.dart';
import 'package:sofra_client/features/location/presentation/location_screen.dart';
import 'package:sofra_client/l10n/app_localizations.dart';

void main() {
  Future<void> pumpScreen(
    WidgetTester tester, {
    required _FakeLocationService service,
    required _FakeLocationRepository repository,
  }) async {
    await tester.pumpWidget(
      MaterialApp(
        locale: const Locale('ar'),
        supportedLocales: AppLocalizations.supportedLocales,
        localizationsDelegates: const [
          AppLocalizations.delegate,
          GlobalMaterialLocalizations.delegate,
          GlobalWidgetsLocalizations.delegate,
          GlobalCupertinoLocalizations.delegate,
        ],
        home: Provider<LocationRepository>.value(
          value: repository,
          child: LocationScreen(locationService: service),
        ),
      ),
    );
    await tester.pumpAndSettle();
  }

  AppLocalizations l10nOf(WidgetTester tester) =>
      AppLocalizations.of(tester.element(find.byType(LocationScreen)));

  Future<void> tapUseMyLocation(WidgetTester tester) async {
    await tester.tap(find.byType(FilledButton));
    await tester.pumpAndSettle();
  }

  testWidgets('renders branch markers and tile attribution', (tester) async {
    final repository = _FakeLocationRepository(
      branches: const [
        MapBranch(
          id: 'b1',
          name: 'Jabal Amman',
          latitude: 31.9512,
          longitude: 35.9234,
        ),
      ],
    );
    await pumpScreen(
      tester,
      service: _FakeLocationService(granted: true),
      repository: repository,
    );

    expect(find.byTooltip('Jabal Amman'), findsOneWidget);
    expect(find.text('© OpenStreetMap contributors'), findsOneWidget);
  });

  testWidgets('permission denial is explained and no coordinates are sent', (
    tester,
  ) async {
    final repository = _FakeLocationRepository();
    await pumpScreen(
      tester,
      service: _FakeLocationService(permission: LocationPermissionState.denied),
      repository: repository,
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(find.byKey(const Key('location-error')), findsOneWidget);
    expect(find.text(l10n.permissionDenied), findsOneWidget);
    expect(repository.submissions, isEmpty);
  });

  testWidgets('"don\'t ask again" is reported like a denial', (tester) async {
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        permission: LocationPermissionState.deniedForever,
      ),
      repository: _FakeLocationRepository(),
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(find.text(l10n.permissionDenied), findsOneWidget);
  });

  testWidgets('disabled location services are distinguished from a denial', (
    tester,
  ) async {
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        permission: LocationPermissionState.serviceDisabled,
      ),
      repository: _FakeLocationRepository(),
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(find.text(l10n.locationServicesDisabled), findsOneWidget);
  });

  testWidgets('a precise fix is submitted and nearby branches are counted', (
    tester,
  ) async {
    final repository = _FakeLocationRepository(
      nearby: const [
        NearbyBranch(branchId: 'b1', branchName: 'Jabal Amman', distanceM: 350),
        NearbyBranch(branchId: 'b2', branchName: 'Abdoun', distanceM: 1800),
      ],
    );
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        granted: true,
        position: const DevicePosition(
          latitude: 31.9512,
          longitude: 35.9234,
          accuracyM: 8,
        ),
      ),
      repository: repository,
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(repository.submissions, [
      [31.9512, 35.9234],
    ]);
    expect(find.text('±8 m'), findsOneWidget);
    expect(find.text(l10n.nearbyBranches(2)), findsOneWidget);
    expect(find.byKey(const Key('location-error')), findsNothing);
  });

  testWidgets('a coarse fix is still usable and its accuracy is shown', (
    tester,
  ) async {
    final repository = _FakeLocationRepository(
      nearby: const [
        NearbyBranch(
          branchId: 'b1',
          branchName: 'Jabal Amman',
          distanceM: 2400,
        ),
      ],
    );
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        granted: true,
        position: const DevicePosition(
          latitude: 31.95,
          longitude: 35.91,
          accuracyM: 1500,
        ),
      ),
      repository: repository,
    );

    await tapUseMyLocation(tester);

    expect(find.text('±1500 m'), findsOneWidget);
    expect(find.byKey(const Key('location-nearby')), findsOneWidget);
    expect(repository.submissions, hasLength(1));
  });

  testWidgets('an unavailable GPS reports the failure without submitting', (
    tester,
  ) async {
    final repository = _FakeLocationRepository();
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        granted: true,
        error: const LocationServiceException(
          LocationServiceFailure.unavailable,
        ),
      ),
      repository: repository,
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(find.text(l10n.locationUnavailable), findsOneWidget);
    expect(repository.submissions, isEmpty);
  });

  testWidgets('a network failure after the fix is reported and retryable', (
    tester,
  ) async {
    final repository = _FakeLocationRepository(
      submitError: const LocationApiException(LocationFailure.network),
    );
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        granted: true,
        position: const DevicePosition(latitude: 31.95, longitude: 35.91),
      ),
      repository: repository,
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(find.text(l10n.authNetworkError), findsOneWidget);
    expect(find.byKey(const Key('location-nearby')), findsNothing);
  });

  testWidgets('tapping the map places a manual pin and searches there', (
    tester,
  ) async {
    final repository = _FakeLocationRepository(
      nearby: const [
        NearbyBranch(branchId: 'b1', branchName: 'Jabal Amman', distanceM: 420),
      ],
    );
    await pumpScreen(
      tester,
      service: _FakeLocationService(granted: true),
      repository: repository,
    );
    final l10n = l10nOf(tester);
    expect(find.text(l10n.tapMapToChoose), findsOneWidget);

    final map = tester.widget<FlutterMap>(find.byType(FlutterMap));
    map.options.onTap?.call(
      TapPosition(Offset.zero, Offset.zero),
      const LatLng(31.9705, 35.9012),
    );
    await tester.pumpAndSettle();

    expect(repository.submissions, [
      [31.9705, 35.9012],
    ]);
    expect(find.text(l10n.nearbyBranches(1)), findsOneWidget);
    expect(find.text(l10n.tapMapToChoose), findsNothing);
  });

  testWidgets(
    'a server error on proximity search is not shown as a network error',
    (tester) async {
      final repository = _FakeLocationRepository(
        submitError: const LocationApiException(
          LocationFailure.server,
          statusCode: 500,
        ),
      );
      await pumpScreen(
        tester,
        service: _FakeLocationService(granted: true),
        repository: repository,
      );
      final l10n = l10nOf(tester);

      await tapUseMyLocation(tester);

      expect(find.text(l10n.locationUnavailable), findsOneWidget);
      expect(find.text(l10n.authNetworkError), findsNothing);
    },
  );

  testWidgets('an empty branch catalogue is stated instead of a blank map', (
    tester,
  ) async {
    await pumpScreen(
      tester,
      service: _FakeLocationService(granted: true),
      repository: _FakeLocationRepository(),
    );
    final l10n = l10nOf(tester);

    expect(find.byKey(const Key('location-branches-empty')), findsOneWidget);
    expect(find.text(l10n.noBranchesOnMap), findsOneWidget);
  });

  testWidgets('an empty nearby result is stated explicitly', (tester) async {
    final repository = _FakeLocationRepository(nearby: const []);
    await pumpScreen(
      tester,
      service: _FakeLocationService(
        granted: true,
        position: const DevicePosition(latitude: 31.95, longitude: 35.91),
      ),
      repository: repository,
    );
    final l10n = l10nOf(tester);

    await tapUseMyLocation(tester);

    expect(find.text(l10n.locationNoBranches), findsOneWidget);
  });

  testWidgets('a failed branch load offers a retry that refetches', (
    tester,
  ) async {
    final repository = _FakeLocationRepository(
      branchesError: const LocationApiException(LocationFailure.network),
    );
    await pumpScreen(
      tester,
      service: _FakeLocationService(granted: true),
      repository: repository,
    );
    final l10n = l10nOf(tester);

    expect(find.text(l10n.offlineState), findsOneWidget);
    repository.branchesError = null;
    repository.branches = const [
      MapBranch(
        id: 'b1',
        name: 'Jabal Amman',
        latitude: 31.9512,
        longitude: 35.9234,
      ),
    ];

    await tester.tap(find.text(l10n.retry));
    await tester.pumpAndSettle();

    expect(find.text(l10n.offlineState), findsNothing);
    expect(find.byTooltip('Jabal Amman'), findsOneWidget);
    expect(repository.fetchCount, 2);
  });
}

class _FakeLocationService implements LocationService {
  _FakeLocationService({
    this.permission = LocationPermissionState.granted,
    this.position = const DevicePosition(latitude: 31.95, longitude: 35.91),
    this.error,
    bool granted = false,
  }) {
    if (granted) permission = LocationPermissionState.granted;
  }

  LocationPermissionState permission;
  DevicePosition position;
  LocationServiceException? error;

  @override
  Future<LocationPermissionState> ensurePermission() async => permission;

  @override
  Future<DevicePosition> currentPosition() async {
    final failure = error;
    if (failure != null) throw failure;
    return position;
  }
}

class _FakeLocationRepository implements LocationRepository {
  _FakeLocationRepository({
    this.branches = const [],
    this.nearby = const [],
    this.branchesError,
    this.submitError,
  });

  List<MapBranch> branches;
  List<NearbyBranch> nearby;
  Object? branchesError;
  Object? submitError;
  final List<List<double>> submissions = [];
  int fetchCount = 0;

  @override
  Future<List<MapBranch>> fetchBranches({int limit = 100}) async {
    fetchCount++;
    final failure = branchesError;
    if (failure != null) throw failure;
    return branches;
  }

  @override
  Future<List<NearbyBranch>> submitLocation({
    required double latitude,
    required double longitude,
    int radiusM = 10000,
  }) async {
    submissions.add([latitude, longitude]);
    final failure = submitError;
    if (failure != null) throw failure;
    return nearby;
  }

  @override
  void dispose() {}
}
