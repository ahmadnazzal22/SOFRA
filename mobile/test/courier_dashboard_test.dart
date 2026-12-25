import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

import 'package:sofra_client/l10n/app_localizations.dart';

import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/models/courier_models.dart';
import 'package:sofra_client/features/courier/presentation/courier_dashboard_screen.dart';

CourierDelivery _delivery({
  String id = '11111111-1111-1111-1111-111111111111',
  String address = 'Al Zarqa, 12 Omar St',
  DeliveryStatus status = DeliveryStatus.awaitingCourier,
}) {
  return CourierDelivery(
    id: id,
    orderId: '22222222-2222-2222-2222-222222222222',
    storeId: '33333333-3333-3333-3333-333333333333',
    branchId: '44444444-4444-4444-4444-444444444444',
    status: status,
    version: 1,
    orderStatus: 'ready',
    total: '9.750',
    currency: 'JOD',
    deliveryAddress: address,
  );
}

class _FakeCourierRepository implements CourierRepository {
  _FakeCourierRepository({
    this.offerList = const [],
    this.activeList = const [],
    this.acceptError,
  });

  List<CourierDelivery> offerList;
  List<CourierDelivery> activeList;
  CourierException? acceptError;
  final List<String> accepted = [];
  final List<String> declined = [];

  @override
  Future<List<CourierDelivery>> offers() async => offerList;

  @override
  Future<List<CourierDelivery>> deliveries({bool activeOnly = false}) async =>
      activeList;

  @override
  Future<CourierDelivery> acceptOffer(String deliveryId) async {
    if (acceptError != null) throw acceptError!;
    accepted.add(deliveryId);
    offerList = [];
    return _delivery(status: DeliveryStatus.assigned);
  }

  @override
  Future<void> declineOffer(String deliveryId, {String? reason}) async {
    declined.add(deliveryId);
    offerList = [];
  }

  @override
  Future<CourierDelivery> delivery(String deliveryId) async =>
      _delivery(status: DeliveryStatus.assigned);

  @override
  Future<CourierDelivery> updateStatus(
    String deliveryId,
    DeliveryStatus status, {
    int? version,
    String? reason,
  }) async =>
      _delivery(status: status);

  @override
  Future<void> submitProof(
    String deliveryId, {
    String? recipientName,
    String? note,
    double? latitude,
    double? longitude,
    String? photoBase64,
    String? photoMediaType,
  }) async {}

  @override
  Future<void> sendLocation(
    String deliveryId, {
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async {}

  @override
  void dispose() {}
}

Future<void> _pump(WidgetTester tester, CourierRepository repository) async {
  await tester.pumpWidget(
    MaterialApp(
      // The app defaults to Arabic; these assertions target the English copy.
      locale: const Locale('en'),
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      home: Provider<CourierRepository>.value(
        value: repository,
        child: CourierDashboardScreen(repository: repository),
      ),
    ),
  );
  await tester.pumpAndSettle();
}

void main() {
  testWidgets('lists an offer with accept and decline actions', (tester) async {
    final repository = _FakeCourierRepository(offerList: [_delivery()]);
    await _pump(tester, repository);

    expect(find.text('Al Zarqa, 12 Omar St'), findsOneWidget);
    expect(find.text('Accept'), findsOneWidget);
    expect(find.text('Decline'), findsOneWidget);
    expect(find.text('9.750 JOD · cash on delivery'), findsOneWidget);
  });

  testWidgets('accepting an offer calls the repository', (tester) async {
    final repository = _FakeCourierRepository(offerList: [_delivery()]);
    await _pump(tester, repository);

    await tester.tap(find.text('Accept'));
    await tester.pumpAndSettle();

    expect(repository.accepted, ['11111111-1111-1111-1111-111111111111']);
    expect(find.text('No offers right now.'), findsOneWidget);
  });

  testWidgets('declining an offer calls the repository', (tester) async {
    final repository = _FakeCourierRepository(offerList: [_delivery()]);
    await _pump(tester, repository);

    await tester.tap(find.text('Decline'));
    await tester.pumpAndSettle();

    expect(repository.declined, ['11111111-1111-1111-1111-111111111111']);
  });

  testWidgets('a taken offer is explained instead of silently failing', (
    tester,
  ) async {
    final repository = _FakeCourierRepository(
      offerList: [_delivery()],
      acceptError: const CourierException(CourierFailure.conflict),
    );
    await _pump(tester, repository);

    await tester.tap(find.text('Accept'));
    await tester.pumpAndSettle();

    expect(find.text('This offer is no longer available.'), findsOneWidget);
  });

  testWidgets('no courier profile is explained', (tester) async {
    final repository = _FakeCourierRepository(
      offerList: [_delivery()],
      acceptError: const CourierException(CourierFailure.forbidden),
    );
    await _pump(tester, repository);

    await tester.tap(find.text('Accept'));
    await tester.pumpAndSettle();

    expect(find.text('Your courier profile is not active.'), findsOneWidget);
  });

  testWidgets('empty offers tab shows the empty state', (tester) async {
    await _pump(tester, _FakeCourierRepository());

    expect(find.text('No offers right now.'), findsOneWidget);
  });

  testWidgets('active tab lists the assigned job', (tester) async {
    final repository = _FakeCourierRepository(
      activeList: [
        _delivery(
          id: 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa',
          address: 'Russeifa, Market St',
          status: DeliveryStatus.pickedUp,
        ),
      ],
    );
    await _pump(tester, repository);

    await tester.tap(find.text('Active'));
    await tester.pumpAndSettle();

    expect(find.text('Russeifa, Market St'), findsOneWidget);
    expect(find.text('I picked up the order'), findsOneWidget);
  });
}
