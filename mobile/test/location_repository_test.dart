import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

import 'package:sofra_client/features/auth/data/auth_api.dart';
import 'package:sofra_client/features/auth/data/auth_models.dart';
import 'package:sofra_client/features/auth/data/auth_session.dart';
import 'package:sofra_client/features/auth/data/auth_token_store.dart';
import 'package:sofra_client/features/location/data/location_repository.dart';

void main() {
  late List<http.Request> requests;

  HttpLocationRepository buildRepository(
    Future<http.Response> Function(http.Request) handler, {
    AuthSession? session,
  }) {
    requests = [];
    return HttpLocationRepository(
      baseUrl: 'https://api.sofra.test',
      authSession: session,
      client: MockClient((request) {
        requests.add(request);
        return handler(request);
      }),
    );
  }

  http.Response json(Object body, int status) => http.Response(
        jsonEncode(body),
        status,
        headers: {'content-type': 'application/json'},
      );

  test('fetchBranches keeps only branches with coordinates', () async {
    final repository = buildRepository(
      (_) async => json([
        {
          'id': 'branch-1',
          'name': 'Jabal Amman',
          'latitude': 31.9512,
          'longitude': 35.9234,
          'city': 'Amman',
          'district': 'Jabal Amman',
          'address': 'Third Circle',
        },
        {'id': 'branch-2', 'name': 'No coords', 'latitude': null, 'longitude': null},
      ], 200),
    );

    final branches = await repository.fetchBranches();

    expect(branches, hasLength(1));
    expect(branches.single.name, 'Jabal Amman');
    expect(requests.single.url.path, '/branches');
    expect(requests.single.url.queryParameters['limit'], '100');
    repository.dispose();
  });

  test('submitLocation sends the coordinates as query parameters', () async {
    final repository = buildRepository(
      (_) async => json({'query': '', 'results': []}, 200),
    );

    await repository.submitLocation(latitude: 31.95, longitude: 35.91);

    final query = requests.single.url.queryParameters;
    expect(requests.single.url.path, '/catalog/search');
    expect(query['latitude'], '31.95');
    expect(query['longitude'], '35.91');
    expect(query['browse'], 'true');
    expect(query['radius_m'], '10000');
    repository.dispose();
  });

  test('nearby results are deduplicated per branch and sorted by distance',
      () async {
    Map<String, dynamic> result(
      String id,
      String name,
      double distance,
    ) =>
        {
          'branch_id': id,
          'branch_name': name,
          'distance_m': distance,
          'delivery_available': true,
          'delivery_fee': '1.500',
          'delivery_fee_currency': 'JOD',
        };
    final repository = buildRepository(
      (_) async => json({
        'query': '',
        'results': [
          result('b1', 'Far', 4200),
          result('b2', 'Near', 350),
          result('b1', 'Far', 3900),
        ],
      }, 200),
    );

    final nearby = await repository.submitLocation(latitude: 31.95, longitude: 35.91);

    expect(nearby.map((b) => b.branchId), ['b2', 'b1']);
    expect(nearby.last.distanceM, 3900);
    expect(nearby.first.currency, 'JOD');
    repository.dispose();
  });

  test('coordinates out of range are rejected before hitting the network',
      () async {
    final repository = buildRepository((_) async => json({}, 200));

    await expectLater(
      repository.submitLocation(latitude: 120, longitude: 35),
      throwsA(
        isA<LocationApiException>().having(
          (e) => e.failure,
          'failure',
          LocationFailure.malformedResponse,
        ),
      ),
    );
    expect(requests, isEmpty);
    repository.dispose();
  });

  test('connection failures surface as network failures', () async {
    final repository = buildRepository(
      (_) async => throw http.ClientException('refused'),
    );

    await expectLater(
      repository.fetchBranches(),
      throwsA(
        isA<LocationApiException>()
            .having((e) => e.failure, 'failure', LocationFailure.network),
      ),
    );
    repository.dispose();
  });

  test('5xx responses surface as server failures', () async {
    final repository = buildRepository((_) async => http.Response('boom', 502));

    await expectLater(
      repository.submitLocation(latitude: 31.95, longitude: 35.91),
      throwsA(
        isA<LocationApiException>()
            .having((e) => e.failure, 'failure', LocationFailure.server)
            .having((e) => e.statusCode, 'statusCode', 502),
      ),
    );
    repository.dispose();
  });

  test('an authenticated session attaches the bearer token', () async {
    final authApi = AuthApi(
      baseUrl: 'https://api.sofra.test',
      client: MockClient((_) async => http.Response('{}', 200)),
    );
    final session = AuthSession(authApi, InMemoryAuthTokenStore());
    await session.adopt(
      AuthTokens(
        accessToken: 'access-1',
        refreshToken: 'refresh-1',
        sessionId: 'session-1',
        expiresAt: DateTime.now().toUtc().add(const Duration(seconds: 120)),
      ),
    );
    final repository = buildRepository(
      (_) async => json({'query': '', 'results': []}, 200),
      session: session,
    );

    await repository.submitLocation(latitude: 31.95, longitude: 35.91);

    expect(requests.single.headers['Authorization'], 'Bearer access-1');
    repository.dispose();
    session.dispose();
  });

  test('a malformed payload is rejected', () async {
    final repository = buildRepository((_) async => json({'results': 'nope'}, 200));

    await expectLater(
      repository.submitLocation(latitude: 31.95, longitude: 35.91),
      throwsA(
        isA<LocationApiException>().having(
          (e) => e.failure,
          'failure',
          LocationFailure.malformedResponse,
        ),
      ),
    );
    repository.dispose();
  });
}
