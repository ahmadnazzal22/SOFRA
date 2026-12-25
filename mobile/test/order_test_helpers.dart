import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:go_router/go_router.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:provider/provider.dart';

import 'package:sofra_client/core/locale/locale_controller.dart';
import 'package:sofra_client/features/auth/data/auth_api.dart';
import 'package:sofra_client/features/auth/data/auth_models.dart';
import 'package:sofra_client/features/auth/data/auth_session.dart';
import 'package:sofra_client/features/auth/data/auth_token_store.dart';
import 'package:sofra_client/features/chat/data/draft_store.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/chat/models/chat_entry.dart';
import 'package:sofra_client/features/location/data/location_service.dart';
import 'package:sofra_client/features/orders/data/ordering_repository.dart';
import 'package:sofra_client/features/orders/models/order_models.dart';
import 'package:sofra_client/l10n/app_localizations.dart';

const testItem = CatalogSearchResult(
  brandId: 'store-1',
  brandName: 'Test Store',
  branchId: 'branch-1',
  branchName: 'Test Branch',
  address: 'Amman',
  timezoneName: 'Asia/Amman',
  menuName: 'Menu',
  categoryName: 'Mains',
  itemId: 'item-1',
  itemName: 'Test Dish',
  description: 'Tasty',
  imageUrl: null,
  price: 2.5,
  currency: 'JOD',
  isAvailable: true,
  distanceMeters: 500,
);

final _testTime = DateTime.utc(2026, 11, 16, 12, 5);

DraftOrderLine testLine({int quantity = 2, CatalogSearchResult? item}) =>
    DraftOrderLine(item: item ?? testItem, quantity: quantity);

CustomerOrder testOrder({
  String status = 'preparing',
  String paymentStatus = 'unpaid',
  String paymentMethod = 'cash_on_delivery',
  String? deliveryStatus,
  String? note,
}) =>
    CustomerOrder(
      id: '7353d016-6323-466d-b450-d9cee72a769a',
      status: status,
      paymentStatus: paymentStatus,
      paymentMethod: paymentMethod,
      currency: 'JOD',
      subtotal: '5.000',
      deliveryFee: '1.500',
      total: '6.500',
      deliveryAddress: 'Amman — Test Street 12',
      deliveryStatus: deliveryStatus,
      customerNote: note,
      createdAt: DateTime.utc(2026, 11, 16, 12),
      items: const [
        OrderItem(
          itemId: 'item-1',
          name: 'Test Dish',
          quantity: 2,
          unitPrice: '2.500',
          lineTotal: '5.000',
        ),
      ],
      events: [
        OrderEvent(
          eventType: 'status_changed',
          newStatus: 'preparing',
          createdAt: _testTime,
        ),
      ],
    );

Future<AuthSession> signedInSession() async {
  final api = AuthApi(
    baseUrl: 'https://api.sofra.test',
    client: MockClient((_) async => http.Response('{}', 200)),
  );
  final session = AuthSession(api, InMemoryAuthTokenStore());
  await session.adopt(
    AuthTokens(
      accessToken: 'access-token',
      refreshToken: 'refresh-token',
      sessionId: 'session-1',
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
    ),
  );
  session.setUser(
    const AppUser(
      id: 'customer-1',
      phoneE164: '+962790000003',
      status: 'active',
      phoneVerified: true,
    ),
  );
  return session;
}

class FakeDraftStore implements DraftStore {
  FakeDraftStore([List<DraftOrderLine> lines = const []])
      : lines = List.of(lines);

  List<DraftOrderLine> lines;
  int saves = 0;
  int clears = 0;

  @override
  Future<void> clear() async {
    clears++;
    lines = const [];
  }

  @override
  Future<List<DraftOrderLine>> load() async => List.of(lines);

  @override
  Future<void> save(List<DraftOrderLine> lines) async {
    saves++;
    this.lines = List.of(lines);
  }
}

class FakeOrderingRepository implements OrderingRepository {
  FakeOrderingRepository({
    this.quoteResult,
    this.created,
    this.orders = const [],
    this.detail,
    this.trackingResult,
    this.paymentAttempt,
  });

  OrderQuote? quoteResult;
  CustomerOrder? created;
  CustomerOrder? detail;
  List<CustomerOrder> orders;
  OrderTracking? trackingResult;
  PaymentAttempt? paymentAttempt;
  Object? quoteError;
  Object? createError;
  Object? listError;
  Object? detailError;
  Object? trackingError;
  Object? paymentError;
  CheckoutRequest? lastRequest;
  String? lastOrderKey;
  String? lastExpectedTotal;
  String? lastPaymentKey;
  int quoteCalls = 0;
  int createCalls = 0;
  int paymentCalls = 0;
  bool disposed = false;

  @override
  Future<CustomerOrder> createOrder(
    CheckoutRequest request, {
    required String idempotencyKey,
    String? expectedTotal,
  }) async {
    createCalls++;
    lastRequest = request;
    lastOrderKey = idempotencyKey;
    lastExpectedTotal = expectedTotal;
    if (createError != null) throw createError!;
    return created ?? testOrder();
  }

  @override
  void dispose() {
    disposed = true;
  }

  @override
  Future<CustomerOrder> getOrder(String orderId) async {
    if (detailError != null) throw detailError!;
    return detail ?? created ?? testOrder();
  }

  @override
  Future<List<CustomerOrder>> listOrders({int offset = 0, int limit = 20}) async {
    if (listError != null) throw listError!;
    return orders;
  }

  @override
  Future<PaymentAttempt> startPayment(
    String orderId, {
    required String idempotencyKey,
  }) async {
    paymentCalls++;
    lastPaymentKey = idempotencyKey;
    if (paymentError != null) throw paymentError!;
    return paymentAttempt ??
        PaymentAttempt(
          id: 'payment-1',
          orderId: orderId,
          status: 'pending',
          amount: '6.500',
          currency: 'JOD',
          checkoutUrl: 'https://secure.paytabs.test/pay/abc',
        );
  }

  @override
  Future<PaymentAttempt?> refreshPayment(String orderId) async {
    if (paymentError != null) throw paymentError!;
    return paymentAttempt;
  }

  @override
  Future<OrderQuote> quote(CheckoutRequest request) async {
    quoteCalls++;
    if (quoteError != null) throw quoteError!;
    return quoteResult ??
        OrderQuote(
          subtotal: '5.000',
          deliveryFee: '1.500',
          total: '6.500',
          currency: 'JOD',
          deliveryDistanceM: 1200,
          paymentMethod: request.paymentMethod,
        );
  }

  @override
  Future<OrderTracking> tracking(String orderId) async {
    if (trackingError != null) throw trackingError!;
    return trackingResult ??
        OrderTracking(
          orderId: orderId,
          orderStatus: 'out_for_delivery',
          deliveryStatus: 'heading_to_customer',
          courierName: 'Test Courier',
          courierPhone: '+962790000004',
          updatedAt: DateTime.utc(2026, 11, 16, 12, 30),
        );
  }
}

class FakeLocationService implements LocationService {
  FakeLocationService({
    this.permission = LocationPermissionState.granted,
    this.position = const DevicePosition(latitude: 31.9539, longitude: 35.9106),
  });

  final LocationPermissionState permission;
  final DevicePosition position;

  @override
  Future<LocationPermissionState> ensurePermission() async => permission;

  @override
  Future<DevicePosition> currentPosition() async => position;
}

void useLargeView(WidgetTester tester) {
  tester.view.physicalSize = const Size(1200, 2400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
}

Widget orderHarness({
  required Widget child,
  required OrderingRepository repository,
  required DraftStore draftStore,
  required AuthSession session,
  Locale locale = const Locale('ar'),
  List<GoRoute> extraRoutes = const [],
}) {
  final router = GoRouter(
    initialLocation: '/',
    routes: [
      GoRoute(path: '/', builder: (context, state) => child),
      ...extraRoutes,
    ],
  );
  return MultiProvider(
    providers: [
      Provider<OrderingRepository>.value(value: repository),
      Provider<DraftStore>.value(value: draftStore),
      ChangeNotifierProvider<AuthSession>.value(value: session),
      ChangeNotifierProvider<LocaleController>(
        create: (_) => LocaleController(),
      ),
    ],
    child: MaterialApp.router(
      routerConfig: router,
      locale: locale,
      supportedLocales: AppLocalizations.supportedLocales,
      localizationsDelegates: const [
        AppLocalizations.delegate,
        GlobalMaterialLocalizations.delegate,
        GlobalWidgetsLocalizations.delegate,
        GlobalCupertinoLocalizations.delegate,
      ],
      builder: (context, routerChild) => Directionality(
        textDirection:
            locale.languageCode == 'ar' ? TextDirection.rtl : TextDirection.ltr,
        child: routerChild ?? const SizedBox.shrink(),
      ),
    ),
  );
}
