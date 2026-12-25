import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/models/courier_models.dart';
import 'package:sofra_client/features/courier/presentation/courier_delivery_screen.dart';
import 'package:sofra_client/features/location/data/location_service.dart';
import 'package:sofra_client/l10n/app_localizations.dart';

const _deliveryId = '11111111-1111-1111-1111-111111111111';

CourierDelivery deliveryAt(DeliveryStatus status, {int version = 3}) {
  return CourierDelivery(
    id: _deliveryId,
    orderId: '22222222-2222-2222-2222-222222222222',
    storeId: '33333333-3333-3333-3333-333333333333',
    branchId: '44444444-4444-4444-4444-444444444444',
    status: status,
    version: version,
    orderStatus: 'ready',
    total: '11.250',
    currency: 'JOD',
    deliveryAddress: 'Al Zarqa, 12 Omar St',
    customerNote: 'Ring twice',
  );
}

class _RecordingRepository implements CourierRepository {
  _RecordingRepository({this.failWith});

  CourierFailure? failWith;
  DeliveryStatus status = DeliveryStatus.assigned;
  final List<(DeliveryStatus, int?)> transitions = [];
  final List<(double, double)> pings = [];
  final List<Map<String, Object?>> proofs = [];

  @override
  Future<CourierDelivery> updateStatus(
    String deliveryId,
    DeliveryStatus next, {
    int? version,
    String? reason,
  }) async {
    transitions.add((next, version));
    if (failWith != null) throw CourierException(failWith!);
    status = next;
    return deliveryAt(next, version: (version ?? 1) + 1);
  }

  @override
  Future<void> sendLocation(
    String deliveryId, {
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async {
    pings.add((latitude, longitude));
  }

  @override
  Future<void> submitProof(
    String deliveryId, {
    String? recipientName,
    String? note,
    double? latitude,
    double? longitude,
    String? photoBase64,
    String? photoMediaType,
  }) async {
    proofs.add({
      'recipient': recipientName,
      'note': note,
      'latitude': latitude,
      'longitude': longitude,
    });
  }

  @override
  Future<List<CourierDelivery>> offers() async => const [];

  @override
  Future<List<CourierDelivery>> deliveries({bool activeOnly = false}) async =>
      const [];

  @override
  Future<CourierDelivery> delivery(String deliveryId) async =>
      deliveryAt(status);

  @override
  Future<CourierDelivery> acceptOffer(String deliveryId) async =>
      deliveryAt(DeliveryStatus.assigned);

  @override
  Future<void> declineOffer(String deliveryId, {String? reason}) async {}

  @override
  void dispose() {}
}

class _FixedLocationService implements LocationService {
  _FixedLocationService({this.permission = LocationPermissionState.granted});

  LocationPermissionState permission;

  @override
  Future<LocationPermissionState> ensurePermission() async => permission;

  @override
  Future<DevicePosition> currentPosition() async =>
      const DevicePosition(latitude: 32.07, longitude: 36.08, accuracyM: 5);
}

Future<void> pumpScreen(
  WidgetTester tester, {
  required CourierDelivery delivery,
  required CourierRepository repository,
  LocationService? locationService,
}) async {
  // The screen navigates back to `/courier` once a job is terminal, so the
  // harness supplies a real router instead of stubbing the navigation out.
  final router = GoRouter(
    initialLocation: '/delivery',
    routes: [
      GoRoute(
        path: '/delivery',
        builder: (context, state) => CourierDeliveryScreen(
          delivery: delivery,
          repository: repository,
          locationService: locationService ?? _FixedLocationService(),
          autoPingInterval: const Duration(hours: 1),
        ),
      ),
      GoRoute(
        path: '/courier',
        builder: (context, state) => const Scaffold(body: Text('courier home')),
      ),
    ],
  );
  await tester.pumpWidget(
    MaterialApp.router(
      locale: const Locale('en'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      routerConfig: router,
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('shows the cash to collect and the next lifecycle step', (
    tester,
  ) async {
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.assigned),
      repository: _RecordingRepository(),
    );

    expect(find.text('Al Zarqa, 12 Omar St'), findsOneWidget);
    expect(find.textContaining('11.250 JOD'), findsOneWidget);
    expect(find.textContaining('Ring twice'), findsOneWidget);
    expect(find.textContaining('Start heading to restaurant'), findsOneWidget);
  });

  testWidgets('the lifecycle button sends the current version', (tester) async {
    final repository = _RecordingRepository();
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.assigned, version: 7),
      repository: repository,
    );

    await tester.tap(find.textContaining('Start heading to restaurant'));
    await tester.pumpAndSettle();

    expect(repository.transitions, [
      (DeliveryStatus.headingToRestaurant, 7),
    ]);
  });

  testWidgets('a 409 from another device is explained', (tester) async {
    final repository = _RecordingRepository(failWith: CourierFailure.conflict);
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.assigned),
      repository: repository,
    );

    await tester.tap(find.textContaining('Start heading to restaurant'));
    await tester.pumpAndSettle();

    expect(
      find.textContaining('changed on another device'),
      findsOneWidget,
    );
  });

  testWidgets('a 403 is explained as not being assigned', (tester) async {
    final repository = _RecordingRepository(failWith: CourierFailure.forbidden);
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.assigned),
      repository: repository,
    );

    await tester.tap(find.textContaining('Start heading to restaurant'));
    await tester.pumpAndSettle();

    expect(find.textContaining('not assigned to this delivery'), findsOneWidget);
  });

  testWidgets('a blocked location permission is explained', (tester) async {
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.headingToCustomer),
      repository: _RecordingRepository(),
      locationService: _FixedLocationService(
        permission: LocationPermissionState.deniedForever,
      ),
    );

    await tester.tap(find.textContaining('Share my location now'));
    await tester.pumpAndSettle();

    expect(
      find.textContaining('Location permission is blocked'),
      findsOneWidget,
    );
  });

  testWidgets('sharing a location sends the GPS fix', (tester) async {
    final repository = _RecordingRepository();
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.headingToCustomer),
      repository: repository,
    );

    await tester.tap(find.textContaining('Share my location now'));
    await tester.pumpAndSettle();

    expect(repository.pings, hasLength(1));
    expect(repository.pings.single.$1, closeTo(32.07, 1e-9));
    expect(repository.pings.single.$2, closeTo(36.08, 1e-9));
  });

  testWidgets('delivering records proof before the status change', (
    tester,
  ) async {
    final repository = _RecordingRepository();
    await pumpScreen(
      tester,
      delivery: deliveryAt(DeliveryStatus.headingToCustomer),
      repository: repository,
    );

    await tester.tap(find.textContaining('collect cash'));
    await tester.pumpAndSettle();

    await tester.enterText(find.byType(TextField).first, 'Layla');
    await tester.tap(find.widgetWithText(FilledButton, 'Delivered'));
    await tester.pumpAndSettle();

    expect(repository.proofs, hasLength(1));
    expect(repository.proofs.single['recipient'], 'Layla');
    expect(repository.proofs.single['latitude'], closeTo(32.07, 1e-9));
    expect(repository.transitions.single.$1, DeliveryStatus.delivered);
  });
}
