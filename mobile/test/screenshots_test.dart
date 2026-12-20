// Renders the implemented driver screen states to `mobile/screenshots/*.png`.
//
// This is a review aid, not a product test: it pumps the real widgets at an
// iPhone-sized viewport with a system Arabic font loaded from the host. Run it
// with `flutter test test/screenshots_test.dart`.
import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';
import 'package:sofra_client/features/checkout/models/order_record.dart';
import 'package:sofra_client/features/courier/data/courier_location_stream.dart';
import 'package:sofra_client/features/courier/data/courier_offer.dart';
import 'package:sofra_client/features/courier/data/courier_repository.dart';
import 'package:sofra_client/features/courier/presentation/courier_screen.dart';
import 'package:sofra_client/features/courier/view_models/courier_view_model.dart';

const _shotKey = ValueKey('screenshot');
late DateTime now;

DeliveryTracking _tracking({
  String state = 'assigned',
  String orderStatus = 'ready',
  String? acceptedAt,
  int? remaining,
  int? eta,
  DeliveryFailureInfo? failure,
  DeliveryProximity? proximity,
  DeliveryGpsExceptionInfo? gpsException,
}) => DeliveryTracking(
  orderId: '11112222',
  orderStatus: orderStatus,
  state: state,
  courier: const CourierInfo(id: 'c1', phone: '+962790000009'),
  assignedAt: '2026-11-25T10:00:00Z',
  acceptedAt: acceptedAt,
  deliveryAddress: 'الزرقاء — حي الجديدة، شارع الأمير محمد',
  total: '2.750',
  currency: 'JOD',
  itemCount: 3,
  remainingDistanceM: remaining,
  estimatedMinutesRemaining: eta,
  etaBasis: eta == null
      ? 'insufficient_movement'
      : 'observed_speed_straight_line',
  failure: failure,
  proximity: proximity,
  gpsException: gpsException,
);

class _Api implements CourierApi {
  @override
  dynamic noSuchMethod(Invocation invocation) => null;

  _Api(this.rows);

  final List<DeliveryTracking> rows;

  @override
  Future<CourierAvailability> availability() async =>
      const CourierAvailability();

  @override
  Future<CourierAvailability> setAvailability({required bool online}) async =>
      CourierAvailability(
        status: online ? 'online' : 'offline',
        receivingOffers: online,
      );

  @override
  Future<List<CourierOffer>> offers() async => const [];

  @override
  Future<DeliveryTracking> acceptOffer(String offerId) async =>
      throw UnimplementedError('offers are not exercised in this test');

  @override
  Future<List<DeliveryTracking>> deliveries() async => rows;

  @override
  Future<DeliveryTracking> delivery(String orderId) async => rows.first;

  @override
  Future<DeliveryTracking> accept(String orderId) async => rows.first;

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) async =>
      rows.first;

  @override
  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  }) async => rows.first;

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) async => rows.first;

  @override
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  }) async => rows.first;

  @override
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  }) async => const LocationExceptionReceipt(
    id: 'exc-1',
    proximityState: 'unknown',
  );

  @override
  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) async => rows.first;
}

class _Stream implements CourierLocationStream {
  final _controller = StreamController<GeoFix>();

  @override
  Stream<GeoFix> positions() => _controller.stream;
}

class _Location implements LocationSource {
  @override
  bool get isDeviceLocation => true;

  @override
  Future<GeoFix> current() async => GeoFix(
    latitude: 32.07,
    longitude: 36.08,
    accuracyM: 6,
    capturedAt: now,
    speedMps: 0,
    speedAccuracyMps: 0.3,
  );
}

CourierViewModel _model(List<DeliveryTracking> rows) => CourierViewModel(
  api: _Api(rows),
  stream: _Stream(),
  locationSource: _Location(),
  clock: () => now,
);

void _feed(CourierViewModel model, {double speed = 0, int count = 3}) {
  for (var i = 0; i < count; i++) {
    now = now.add(const Duration(seconds: 3));
    model.recordReading(
      GeoFix(
        latitude: 32.07,
        longitude: 36.08,
        accuracyM: 6,
        capturedAt: now,
        speedMps: speed,
        speedAccuracyMps: 0.3,
      ),
    );
  }
}

Future<bool> _loadFont() async {
  const candidates = [
    r'C:\Windows\Fonts\tahoma.ttf',
    r'C:\Windows\Fonts\segoeui.ttf',
    r'C:\Windows\Fonts\arial.ttf',
    '/System/Library/Fonts/Supplemental/Arial.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
  ];
  for (final path in candidates) {
    final file = File(path);
    if (!file.existsSync()) continue;
    final bytes = file.readAsBytesSync();
    final loader = FontLoader('ShotFont')
      ..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
    await loader.load();
    return true;
  }
  return false;
}

/// `flutter test` does not bundle MaterialIcons, so every icon renders as an
/// empty square unless the SDK's font is loaded explicitly.
Future<void> _loadIcons() async {
  final root = Platform.environment['FLUTTER_ROOT'];
  if (root == null) return;
  final file = File(
    '$root/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
  );
  if (!file.existsSync()) return;
  final bytes = file.readAsBytesSync();
  final loader = FontLoader('MaterialIcons')
    ..addFont(Future<ByteData>.value(ByteData.sublistView(bytes)));
  await loader.load();
}

Future<void> _shoot(
  WidgetTester tester,
  CourierViewModel model,
  String name,
) async {
  tester.view.physicalSize = const Size(780, 1688);
  tester.view.devicePixelRatio = 2;
  addTearDown(tester.view.reset);

  await tester.pumpWidget(
    RepaintBoundary(
      key: _shotKey,
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        locale: const Locale('ar', 'JO'),
        supportedLocales: const [Locale('ar', 'JO')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        theme: ThemeData(
          useMaterial3: true,
          fontFamily: 'ShotFont',
          colorScheme: ColorScheme.fromSeed(
            seedColor: const Color(0xFF31594D),
            surface: const Color(0xFFFFFCF6),
          ),
          scaffoldBackgroundColor: const Color(0xFFF4F3EB),
          appBarTheme: const AppBarTheme(
            backgroundColor: Color(0xFFF4F3EB),
            surfaceTintColor: Colors.transparent,
          ),
        ),
        builder: (context, child) => Directionality(
          textDirection: TextDirection.rtl,
          child: child ?? const SizedBox.shrink(),
        ),
        home: CourierScreen(repository: model.api, viewModel: model),
      ),
    ),
  );
  await tester.pumpAndSettle();

  final boundary = tester.renderObject<RenderRepaintBoundary>(
    find.byKey(_shotKey),
  );
  final image = await tester.runAsync(() => boundary.toImage(pixelRatio: 2));
  final bytes = await tester.runAsync(
    () => image!.toByteData(format: ui.ImageByteFormat.png),
  );
  final directory = Directory('screenshots')..createSync(recursive: true);
  File('${directory.path}/$name.png').writeAsBytesSync(
    bytes!.buffer.asUint8List(),
  );
}

void main() {
  setUp(() {
    now = DateTime.utc(2026, 11, 25, 10);
  });

  testWidgets('render the driver states', (tester) async {
    final hasFont = await _loadFont();
    if (!hasFont) {
      markTestSkipped('No system Arabic font available on this host.');
      return;
    }
    await _loadIcons();

    await _shoot(tester, _model(const []), '01_ready');
    await tester.pumpWidget(const SizedBox.shrink());

    final moving = _model([_tracking(remaining: 1500, eta: 6)]);
    _feed(moving, speed: 9, count: 1);
    await _shoot(tester, moving, '02_moving_gate');
    await tester.pumpWidget(const SizedBox.shrink());

    final stopped = _model([_tracking(remaining: 1500, eta: 6)]);
    _feed(stopped);
    await _shoot(tester, stopped, '03_stopped_ready');
    await tester.pumpWidget(const SizedBox.shrink());

    final enRoute = _model([
      _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
        acceptedAt: '2026-11-25T10:01:00Z',
        remaining: 1200,
        eta: 5,
      ),
    ]);
    _feed(enRoute);
    await _shoot(tester, enRoute, '04_en_route');
    await tester.pumpWidget(const SizedBox.shrink());

    final closed = _model(const []);
    closed.closedOrderId = '11112222';
    await _shoot(tester, closed, '05_closed');
    await tester.pumpWidget(const SizedBox.shrink());

    // A recorded failure: the trip is not delivered, not cancelled, and waits
    // for the administrative review. No financial claim is shown.
    final failed = _model([
      _tracking(
        state: 'delivery_failed',
        orderStatus: 'delivery_failed',
        acceptedAt: '2026-11-25T10:01:00Z',
        remaining: 40,
        failure: const DeliveryFailureInfo(
          reason: 'wrong_address',
          status: 'pending_review',
          reportedAt: '2026-11-25T10:20:00Z',
          note: 'المبنى في الجهة المقابلة ولا يوجد مدخل مطابق للعنوان.',
        ),
        proximity: const DeliveryProximity(
          state: 'unknown',
          distanceM: 420,
        ),
      ),
    ]);
    await _shoot(tester, failed, '06_failure_review');
    await tester.pumpWidget(const SizedBox.shrink());

    // An approved administrative GPS exception: the final action is available
    // without local stop evidence, and the screen says what that means.
    final excepted = _model([
      _tracking(
        state: 'picked_up',
        orderStatus: 'out_for_delivery',
        acceptedAt: '2026-11-25T10:01:00Z',
        remaining: 60,
        eta: 2,
        gpsException: const DeliveryGpsExceptionInfo(
          id: 'gps-1',
          status: 'approved',
          reason: 'الجهاز لا يوفّر سرعة داخل المول',
          requestedAt: '2026-11-25T10:10:00Z',
          decidedAt: '2026-11-25T10:12:00Z',
        ),
      ),
    ]);
    await _shoot(tester, excepted, '07_gps_exception');
  });
}
