/// Linked Flutter ↔ Backend ↔ Admin evidence harness.
///
/// This is a harness, not a production path. It imports the same repositories
/// and API client used by the app, points them at the disposable backend
/// supplied by `backend/tests/linked_order_journey_harness.py`, and writes only
/// the order id and server totals back into the shared manifest.
library;

import 'dart:convert';
import 'dart:io';

import 'package:sofra_client/core/api_client.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/checkout/data/checkout_repository.dart';
import 'package:sofra_client/features/checkout/data/orders_repository.dart';

void check(bool condition, String message) {
  if (!condition) throw StateError(message);
}

String _arg(List<String> args, String name) {
  final index = args.indexOf(name);
  if (index == -1 || index + 1 >= args.length) {
    throw ArgumentError('Missing $name');
  }
  return args[index + 1];
}

Future<void> main(List<String> args) async {
  try {
    final phase = _arg(args, '--phase');
    final manifestPath = _arg(args, '--manifest');
    final file = File(manifestPath);
    final manifest = jsonDecode(await file.readAsString()) as Map<String, dynamic>;

    final baseUrl = manifest['backend_url'] as String;
    final phone = manifest['customer_phone'] as String;
    final password = Platform.environment['SOFRA_LINKED_CUSTOMER_PASSWORD'];
    check(password != null && password.isNotEmpty, 'No customer password');

    // Login through the production API layer. A closure supplies the token to
    // the same repositories the checkout screen uses; no mock client is used.
    final authApi = ApiClient(baseUrl: baseUrl);
    final session = await authApi.postJson(
      '/auth/login',
      body: {'phone': phone, 'password': password},
      auth: false,
    );
    final accessToken = session['access_token'] as String?;
    check(accessToken != null && accessToken.isNotEmpty, 'No access token');
    Future<String?> token({bool forceRefresh = false}) async => accessToken;

    final catalog = HttpCatalogRepository(baseUrl: baseUrl);
    final checkout = CheckoutRepository(baseUrl: baseUrl, token: token);
    final orders = OrdersRepository(baseUrl: baseUrl, token: token);
    try {
      if (phase == 'create') {
        final query = manifest['catalog_query'] as String;
        final itemId = manifest['item_id'] as String;
        final latitude = (manifest['latitude'] as num).toDouble();
        final longitude = (manifest['longitude'] as num).toDouble();

        final results = await catalog.search(
          query,
          filters: CatalogSearchFilters(
            latitude: latitude,
            longitude: longitude,
            limit: 20,
          ),
        );
        check(
          results.any((row) => row.itemId == itemId && row.canAdd),
          'Live catalog search did not return the orderable seeded item.',
        );
        stdout.writeln(
          'LINKED_FLUTTER catalog item=$itemId results=${results.length}',
        );

        final quote = await checkout.quote(
          branchId: manifest['branch_id'] as String,
          items: [
            (itemId: itemId, quantity: 2),
          ],
          deliveryAddress: 'عمّان - مسار الربط',
          latitude: latitude,
          longitude: longitude,
        );
        final order = await orders.createOrder(
          quote: quote,
          idempotencyKey: 'linked-e2e:${DateTime.now().microsecondsSinceEpoch}',
          items: [
            (itemId: itemId, quantity: 2),
          ],
          deliveryAddress: 'عمّان - مسار الربط',
          latitude: latitude,
          longitude: longitude,
        );
        check(order.status == 'pending', 'New order must start pending.');
        check(order.total == quote.total, 'Order total differs from the quote.');
        manifest['order_id'] = order.id;
        manifest['quote_total'] = quote.total;
        await file.writeAsString(jsonEncode(manifest));
        stdout.writeln(
          'LINKED_FLUTTER create order=${order.id} status=${order.status} '
          'total=${order.total}',
        );
        return;
      }

      if (phase == 'verify') {
        final orderId = manifest['order_id'] as String;
        final expectedTotal = manifest['quote_total'] as String;
        final order = await orders.fetchOrder(orderId);
        check(order.id == orderId, 'Flutter read a different order id.');
        check(order.status == 'accepted', 'Admin transition not visible in Flutter.');
        check(order.total == expectedTotal, 'Server total changed after transition.');
        final transition = order.events.where(
          (event) =>
              event.newStatus == 'accepted' &&
              event.eventType == 'status_transition',
        );
        check(
          transition.any((event) => event.actorType == 'admin'),
          'No admin-authored transition in the Flutter timeline.',
        );
        stdout.writeln(
          'LINKED_FLUTTER verify order=${order.id} status=${order.status} '
          'total=${order.total} events=${order.events.length} '
          'admin_transition=true',
        );
        return;
      }

      throw ArgumentError('Unknown phase: $phase');
    } finally {
      catalog.dispose();
      checkout.close();
      orders.close();
      authApi.close();
    }
  } catch (error) {
    stderr.writeln('LINKED_FLUTTER ERROR: $error');
    exitCode = 1;
  }
}
