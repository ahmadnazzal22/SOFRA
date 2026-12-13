import 'package:http/http.dart' as http;

import '../../../core/api_client.dart';
import '../../checkout/models/order_record.dart';
import 'courier_offer.dart';

/// The category of a courier call failure.
///
/// The HTTP status alone is not enough: a 409 can mean "the trip is over" or
/// "this location report is stale", and only a state refetch can tell them
/// apart. Callers branch on [CourierFailureKind], never on [statusCode].
enum CourierFailureKind {
  /// The request never reached the server (socket, DNS, TLS, connection reset).
  network,

  /// The request may or may not have been applied: the outcome is unknown and
  /// must be resolved by reading state before any resend.
  timeout,

  unauthorized,
  forbidden,
  notFound,

  /// A rejected payload (HTTP 422): stale timestamp or invalid coordinates.
  invalid,

  /// HTTP 429 with an optional `Retry-After` delay.
  throttled,

  /// HTTP 409. Terminal or retryable is decided by the delivery state, not by
  /// the status code.
  conflict,

  /// HTTP 5xx.
  server,

  /// HTTP 503: the delivery tracking surface is disabled on this server.
  unavailable,

  malformed,
  unexpected,
}

/// A failure the courier UI can explain in Arabic.
///
/// [message] is always user-facing Arabic. The backend's English `detail` is
/// kept in [debugDetail] for logs only and is never rendered.
class CourierException implements Exception {
  const CourierException(
    this.message, {
    this.kind = CourierFailureKind.unexpected,
    this.statusCode,
    this.retryAfter,
    this.terminal = false,
    this.debugDetail,
    this.reasonCode,
  });

  final String message;
  final CourierFailureKind kind;
  final int? statusCode;

  /// Stable server reason (`X-Sofra-Reason`), when one was sent. Never rendered
  /// directly; it selects an Arabic message and the retry decision.
  final String? reasonCode;

  /// Server-requested delay (429 `Retry-After`).
  final Duration? retryAfter;

  /// Set only after a state refetch proved the delivery is closed. A 409 never
  /// sets this on its own.
  final bool terminal;

  final String? debugDetail;

  bool get isTransport => kind == CourierFailureKind.network;

  /// Whether repeating the call can succeed without a state change.
  bool get isRetryable => switch (kind) {
    CourierFailureKind.network ||
    CourierFailureKind.timeout ||
    CourierFailureKind.throttled ||
    CourierFailureKind.server ||
    CourierFailureKind.conflict => !terminal,
    _ => false,
  };

  CourierException asTerminal(String message) => CourierException(
    message,
    kind: CourierFailureKind.conflict,
    statusCode: statusCode,
    terminal: true,
    debugDetail: debugDetail,
    reasonCode: reasonCode,
  );

  @override
  String toString() => 'CourierException($kind, status: $statusCode, $message)';
}

/// The five reasons the server accepts for a failed delivery (decision A1).
enum DeliveryFailureReason {
  customerUnreachable('customer_unreachable', 'تعذّر الوصول إلى العميل'),
  customerRefused('customer_refused', 'رفض العميل الاستلام'),
  wrongAddress('wrong_address', 'العنوان غير صحيح'),
  accessIssue('access_issue', 'تعذّر الوصول إلى الموقع'),
  other('other', 'سبب آخر');

  const DeliveryFailureReason(this.wire, this.label);

  /// The exact server value. Never localised.
  final String wire;

  /// Arabic label shown to the courier.
  final String label;

  /// Only ``other`` requires the courier's own note.
  bool get requiresNote => this == DeliveryFailureReason.other;
}

/// The server's answer to a recorded out-of-address hand-over.
class LocationExceptionReceipt {
  const LocationExceptionReceipt({
    required this.id,
    required this.proximityState,
    this.distanceM,
  });

  factory LocationExceptionReceipt.fromJson(Map<String, dynamic> json) {
    final id = json['id'];
    if (id is! String) {
      throw const FormatException('Invalid location exception response.');
    }
    return LocationExceptionReceipt(
      id: id,
      proximityState: json['proximity_state'] as String? ?? 'unknown',
      distanceM: (json['distance_m'] as num?)?.toInt(),
    );
  }

  final String id;
  final String proximityState;
  final int? distanceM;
}

/// The courier half of the delivery API.
///
/// Every mutation accepts an optional ``idempotencyKey``; when it is sent the
/// server applies the transition at most once per key and reusing a key with a
/// different payload is refused. The client never relies on its own memory to
/// prevent a duplicate.
abstract interface class CourierApi {
  Future<List<DeliveryTracking>> deliveries();

  /// The courier's online/offline state, wallet and the reasons offers may be
  /// withheld. Answers 403 for a non-courier account.
  Future<CourierAvailability> availability();

  /// Idempotent online/offline switch. Going offline never cancels an accepted
  /// task; it only stops new offers.
  Future<CourierAvailability> setAvailability({required bool online});

  /// Trips offered to this courier and not yet accepted or expired.
  Future<List<CourierOffer>> offers();

  /// Accepts an offer by the offer's own id, not the order id.
  Future<DeliveryTracking> acceptOffer(String offerId);

  /// Re-reads one delivery. This is the only way to resolve an ambiguous
  /// mutation (timeout) or a conflict (409).
  Future<DeliveryTracking> delivery(String orderId);

  Future<DeliveryTracking> accept(String orderId);

  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey});

  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  });

  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  });

  /// Reports "could not deliver". Never marks the order delivered.
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  });

  /// Asks an authorized administrator to allow a final action without local
  /// stop evidence. The courier can never approve this themselves.
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  });

  /// Records an out-of-address hand-over; the server measures the distance.
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  });

  /// Declines an offer. Optional so older fakes keep compiling.
  Future<CourierOfferRejection?> rejectOffer(String offerId) async => null;

  /// Full wallet snapshot with transactions. Optional; the availability
  /// endpoint already carries the balance and limit.
  Future<CourierWalletDetail?> wallet() async => null;

  /// Declares a cash transfer to the operator. Optional.
  Future<CashSettlement?> declareSettlement({
    required String amount,
    String? transferReference,
    required String idempotencyKey,
  }) async => null;

  /// My settlements, newest first. Optional.
  Future<List<CashSettlement>> settlements() async => const [];

  /// Orders and deliveries seen before, newest first. Optional.
  Future<List<OrderRecord>> history() async => const [];

  /// Records a COD collection. Optional.
  Future<bool> recordCodCollection({
    required String orderId,
    required String amount,
  }) async => false;
}

class CourierRepository implements CourierApi {
  CourierRepository({
    required String baseUrl,
    http.Client? client,
    TokenProvider? token,
  }) : _api = ApiClient(baseUrl: baseUrl, client: client, tokenProvider: token);

  final ApiClient _api;

  @override
  Future<List<DeliveryTracking>> deliveries() async {
    try {
      final rows = await _api.getJsonList('/courier/deliveries');
      return [
        for (final row in rows)
          if (row is Map<String, dynamic>) DeliveryTracking.fromJson(row),
      ];
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة قائمة التوصيلات. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<DeliveryTracking> delivery(String orderId) async {
    try {
      final json = await _api.getJson('/orders/$orderId/delivery');
      return DeliveryTracking.fromJson(json);
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة حالة الطلب. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<CourierAvailability> availability() async {
    try {
      return CourierAvailability.fromJson(
        await _api.getJson('/courier/availability'),
      );
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة حالة الاستلام. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<CourierAvailability> setAvailability({required bool online}) async {
    try {
      return CourierAvailability.fromJson(
        await _api.putJson(
          '/courier/availability',
          body: {'status': online ? 'online' : 'offline'},
        ),
      );
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر تحديث حالة الاستلام. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<List<CourierOffer>> offers() async {
    try {
      final rows = await _api.getJsonList('/courier/offers');
      return [
        for (final row in rows)
          if (row is Map<String, dynamic>) CourierOffer.fromJson(row),
      ];
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة العروض. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<DeliveryTracking> acceptOffer(String offerId) =>
      _post('/courier/offers/$offerId/accept');

  @override
  Future<DeliveryTracking> accept(String orderId) =>
      _post('/orders/$orderId/delivery/accept');

  @override
  Future<DeliveryTracking> pickup(String orderId, {String? idempotencyKey}) =>
      _post(
        '/orders/$orderId/delivery/pickup',
        idempotencyKey: idempotencyKey,
      );

  @override
  Future<DeliveryTracking> reportLocation({
    required String orderId,
    required double latitude,
    required double longitude,
    double? accuracyM,
    DateTime? recordedAt,
  }) => _post(
    '/orders/$orderId/delivery/location',
    body: {
      'latitude': latitude,
      'longitude': longitude,
      'accuracy_m': ?accuracyM,
      // The server refuses fixes older than 10 minutes and future-dated ones,
      // so the device's capture time is sent explicitly, always in UTC. A speed
      // is deliberately not sent: the contract rejects unknown fields and the
      // server never validates a client speed.
      if (recordedAt != null) 'recorded_at': recordedAt.toUtc().toIso8601String(),
    },
  );

  @override
  Future<DeliveryTracking> complete(
    String orderId, {
    String? reason,
    String? idempotencyKey,
    String? locationExceptionId,
    String proofType = 'none',
    String? proofReference,
  }) => _post(
    '/orders/$orderId/delivery/complete',
    idempotencyKey: idempotencyKey,
    body: {
      if (reason != null && reason.isNotEmpty) 'reason': reason,
      'location_exception_id': ?locationExceptionId,
      'proof_type': proofType,
      if (proofReference != null && proofReference.isNotEmpty)
        'proof_reference': proofReference,
    },
  );

  @override
  Future<DeliveryTracking> failDelivery(
    String orderId, {
    required DeliveryFailureReason reason,
    String? note,
    String? idempotencyKey,
    String? locationExceptionId,
  }) => _post(
    '/orders/$orderId/delivery/failed',
    idempotencyKey: idempotencyKey,
    body: {
      'reason': reason.wire,
      if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
      'location_exception_id': ?locationExceptionId,
    },
  );

  @override
  Future<DeliveryTracking> requestGpsException(
    String orderId, {
    required String reason,
    String? idempotencyKey,
  }) => _post(
    '/orders/$orderId/delivery/gps-exception',
    idempotencyKey: idempotencyKey,
    body: {'reason': reason},
  );

  @override
  Future<LocationExceptionReceipt> recordLocationException(
    String orderId, {
    required String reason,
    String? note,
    String? idempotencyKey,
  }) async {
    try {
      final json = await _api.postJson(
        '/orders/$orderId/delivery/location-exception',
        headers: _idempotencyHeaders(idempotencyKey),
        body: {
          'reason': reason,
          if (note != null && note.trim().isNotEmpty) 'note': note.trim(),
        },
      );
      return LocationExceptionReceipt.fromJson(json);
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة رد الخادم. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<CourierOfferRejection> rejectOffer(String offerId) async {
    try {
      return CourierOfferRejection.fromJson(
        await _api.postJson('/courier/offers/$offerId/reject'),
      );
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة رد الخادم. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<CourierWalletDetail> wallet() async {
    try {
      return CourierWalletDetail.fromJson(await _api.getJson('/courier/wallet'));
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة المحفظة. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<CashSettlement> declareSettlement({
    required String amount,
    String? transferReference,
    required String idempotencyKey,
  }) async {
    try {
      return CashSettlement.fromJson(
        await _api.postJson(
          '/courier/settlements',
          body: {
            'amount': amount,
            if (transferReference != null && transferReference.trim().isNotEmpty)
              'transfer_reference': transferReference.trim(),
            'idempotency_key': idempotencyKey,
          },
        ),
      );
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة رد الخادم. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<List<CashSettlement>> settlements() async {
    try {
      final rows = await _api.getJsonList('/courier/settlements');
      return [
        for (final row in rows)
          if (row is Map<String, dynamic>) CashSettlement.fromJson(row),
      ];
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة التسويات. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<List<OrderRecord>> history() async {
    try {
      final rows = await _api.getJsonList('/orders');
      return [
        for (final row in rows)
          if (row is Map<String, dynamic>) OrderRecord.fromJson(row),
      ];
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة سجل الطلبات. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  @override
  Future<bool> recordCodCollection({
    required String orderId,
    required String amount,
  }) async {
    try {
      await _api.postJson(
        '/courier/cod/collections',
        body: {'order_id': orderId, 'amount': amount},
      );
      return true;
    } on ApiException catch (error) {
      throw _translate(error);
    }
  }

  static Map<String, String> _idempotencyHeaders(String? key) =>
      key == null || key.isEmpty ? const {} : {'Idempotency-Key': key};

  Future<DeliveryTracking> _post(
    String path, {
    Object? body,
    String? idempotencyKey,
  }) async {
    try {
      final json = await _api.postJson(
        path,
        headers: _idempotencyHeaders(idempotencyKey),
        body: body ?? const <String, dynamic>{},
      );
      return DeliveryTracking.fromJson(json);
    } on ApiException catch (error) {
      throw _translate(error);
    } on FormatException {
      throw const CourierException(
        'تعذّر قراءة رد الخادم. حاول مجدداً.',
        kind: CourierFailureKind.malformed,
      );
    }
  }

  /// Maps the transport-level failure onto a courier category and an Arabic
  /// message. The server's English `detail` is retained only for debugging.
  CourierException _translate(ApiException error) {
    final status = error.statusCode;
    final kind = switch (error.failure) {
      ApiFailure.connection => CourierFailureKind.network,
      ApiFailure.timeout => CourierFailureKind.timeout,
      ApiFailure.unauthorized => CourierFailureKind.unauthorized,
      ApiFailure.malformedResponse => CourierFailureKind.malformed,
      ApiFailure.http => switch (status) {
        401 => CourierFailureKind.unauthorized,
        403 => CourierFailureKind.forbidden,
        404 => CourierFailureKind.notFound,
        409 => CourierFailureKind.conflict,
        422 => CourierFailureKind.invalid,
        429 => CourierFailureKind.throttled,
        503 => CourierFailureKind.unavailable,
        final code? when code >= 500 => CourierFailureKind.server,
        _ => CourierFailureKind.unexpected,
      },
    };
    return CourierException(
      _messageFor(kind, error.retryAfter, error.reasonCode),
      kind: kind,
      statusCode: status,
      retryAfter: error.retryAfter,
      debugDetail: error.detail,
      reasonCode: error.reasonCode,
    );
  }

  /// A stable server reason wins over the generic message: it is the only way
  /// to explain a refused idempotency key or a missing note accurately.
  static String? _reasonMessage(String? reasonCode) => switch (reasonCode) {
    'idempotency_key_reused' =>
      'أُرسل هذا الطلب سابقاً بمحتوى مختلف. لم يُنفَّذ أي إجراء جديد.',
    'idempotency_key_invalid' =>
      'تعذّر تأمين الطلب من التكرار (مفتاح غير صالح). أعد المحاولة.',
    'delivery_already_failed' =>
      'سُجّل تعذّر التسليم مسبقاً بسبب آخر. راجع حالة الطلب.',
    'delivery_not_picked_up' => 'لا يمكن تسجيل تعذّر التسليم قبل الاستلام.',
    'delivery_not_active' => 'هذا التوصيل لم يعد نشطاً.',
    'delivery_not_failed' => 'هذا التوصيل ليس في حالة تعذّر التسليم.',
    'delivery_failure_note_required' => 'اكتب سبب تعذّر التسليم.',
    'delivery_failure_reason_invalid' => 'اختر سبباً معتمداً لتعذّر التسليم.',
    'location_exception_reason_required' => 'اكتب سبب تسجيل الموقع خارج العنوان.',
    'gps_exception_reason_required' => 'اكتب سبب استثناء GPS.',
    'gps_exception_note_required' => 'اكتب سبب رفض الاستثناء.',
    'courier_offline' => 'أنت غير متصل الآن؛ لن تصلك عروض جديدة.',
    _ => null,
  };

  static String _messageFor(
    CourierFailureKind kind,
    Duration? retryAfter,
    String? reasonCode,
  ) =>
      _reasonMessage(reasonCode) ??
      switch (kind) {
        CourierFailureKind.network =>
          'لا يوجد اتصال بالخادم. آخر موقع محفوظ وسيُرسل عند عودة الشبكة.',
        CourierFailureKind.timeout =>
          'تأخّر رد الخادم ولم نعرف النتيجة. سنتحقق من حالة الطلب قبل أي إعادة إرسال.',
        CourierFailureKind.unauthorized => 'انتهت الجلسة. سجّل الدخول من جديد.',
        CourierFailureKind.forbidden =>
          'لا تملك صلاحية تنفيذ هذا الإجراء على هذا الطلب.',
        CourierFailureKind.notFound => 'هذا الطلب غير متاح لك أو أُغلق.',
        CourierFailureKind.invalid =>
          'رفض الخادم هذه القراءة. لم تتغيّر حالة الطلب.',
        CourierFailureKind.throttled =>
          'عدد كبير من تحديثات الموقع. سنعيد المحاولة بعد '
              '${retryAfter?.inSeconds ?? 30} ثانية.',
        CourierFailureKind.conflict => 'تغيّرت حالة هذا الطلب. جارٍ التحقق.',
        CourierFailureKind.server =>
          'خطأ مؤقت في الخادم. أعد المحاولة بعد قليل.',
        CourierFailureKind.unavailable =>
          'خدمة تتبّع التوصيل غير مفعّلة على هذا الخادم.',
        CourierFailureKind.malformed => 'تعذّر قراءة رد الخادم. حاول مجدداً.',
        CourierFailureKind.unexpected => 'تعذّر إكمال العملية. حاول مجدداً.',
      };
}
