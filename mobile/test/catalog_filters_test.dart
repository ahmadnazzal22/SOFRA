import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';

http.Response _json(Object body, int status) => http.Response(
  jsonEncode(body),
  status,
  headers: const {'content-type': 'application/json; charset=utf-8'},
);

Map<String, dynamic> _row({
  required String itemId,
  required Object price,
  required bool orderable,
}) =>
    {
      'brand_id': 'br1',
      'brand_name': 'مطعم الاختبار',
      'branch_id': 'b1',
      'branch_name': 'فرع الاختبار',
      'timezone_name': 'Asia/Amman',
      'menu_name': 'الرئيسية',
      'category_name': 'وجبات',
      'item_id': itemId,
      'item_name': 'مندي',
      'currency': 'JOD',
      'price': price,
      'is_available': true,
      'is_orderable': orderable,
      'branch_service_status': orderable ? 'open' : 'temporarily_closed',
      'delivery_available': orderable,
      'is_test_data': true,
      'branch_city': 'الزرقاء',
      'branch_district': 'الجبيهة',
      'distance_m': '1200',
    };

void main() {
  test('search sends every supported filter as a query parameter', () async {
    Uri? seen;
    final client = MockClient((request) async {
      seen = request.url;
      return _json({'results': <dynamic>[]}, 200);
    });
    final repository = HttpCatalogRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    await repository.search(
      ' برجر ',
      filters: const CatalogSearchFilters(
        latitude: 31.95,
        longitude: 35.91,
        radiusM: 5000,
        city: ' عمان ',
        district: ' الجبيهة ',
        browse: true,
        maxPrice: 7.5,
        priceCurrency: 'JOD',
        limit: 40,
      ),
    );

    expect(seen!.path, '/catalog/search');
    expect(seen!.queryParameters['q'], 'برجر');
    expect(seen!.queryParameters['latitude'], '31.95');
    expect(seen!.queryParameters['longitude'], '35.91');
    expect(seen!.queryParameters['radius_m'], '5000');
    expect(seen!.queryParameters['city'], 'عمان');
    expect(seen!.queryParameters['district'], 'الجبيهة');
    expect(seen!.queryParameters['browse'], 'true');
    expect(seen!.queryParameters['max_price'], '7.50');
    expect(seen!.queryParameters['price_currency'], 'JOD');
    expect(seen!.queryParameters['limit'], '40');
  });

  test('omits optional filters instead of sending empty or negative values', () async {
    Uri? seen;
    final client = MockClient((request) async {
      seen = request.url;
      return _json({'results': <dynamic>[]}, 200);
    });
    final repository = HttpCatalogRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    await repository.search(
      'قهوة',
      filters: const CatalogSearchFilters(
        city: '  ',
        district: '',
        maxPrice: -1,
      ),
    );

    expect(seen!.queryParameters.containsKey('browse'), isFalse);
    expect(seen!.queryParameters.containsKey('city'), isFalse);
    expect(seen!.queryParameters.containsKey('district'), isFalse);
    expect(seen!.queryParameters.containsKey('max_price'), isFalse);
    expect(seen!.queryParameters['price_currency'], 'JOD');
  });

  test('keeps zero prices and skips only malformed rows', () async {
    final client = MockClient((request) async => _json({
      'results': [
        _row(itemId: 'i1', price: '0.000', orderable: true),
        {'item_id': 'broken', 'is_available': 'yes'},
        _row(itemId: 'i2', price: 0, orderable: false),
      ],
    }, 200));
    final repository = HttpCatalogRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    final results = await repository.search('مندي');

    expect(results.map((row) => row.itemId), ['i1', 'i2']);
    expect(results.first.price, 0);
    expect(results.first.formattedPrice, '\u20660.00\u2069 د.أ');
    expect(results.first.canAdd, isTrue);
    expect(results.last.price, 0);
    expect(results.last.canAdd, isFalse);
    expect(results.last.unavailableReason, contains('الفرع مغلق'));
    expect(results.last.branchCity, 'الزرقاء');
    expect(results.last.isTestData, isTrue);
  });

  test('branch status is read from the server endpoint', () async {
    Uri? seen;
    final client = MockClient((request) async {
      seen = request.url;
      return _json({
        'branch_id': 'b9',
        'is_open': true,
        'is_temporarily_closed': true,
        'accepts_orders': false,
        'source': 'schedule',
        'checked_at': '2026-11-25T12:00:00Z',
        'reason': 'الفرع مغلق مؤقتاً',
      }, 200);
    });
    final repository = HttpCatalogRepository(
      baseUrl: 'http://localhost:8000',
      client: client,
    );

    final status = await repository.branchStatus('b9');

    expect(seen!.path, '/branches/b9/status');
    expect(status.canAcceptOrders, isFalse);
    expect(status.reason, 'الفرع مغلق مؤقتاً');
  });
}
