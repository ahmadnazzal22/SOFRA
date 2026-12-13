import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/data/assistant_repository.dart';
import 'package:sofra_client/features/chat/data/catalog_repository.dart';
import 'package:sofra_client/features/chat/models/catalog_search_result.dart';
import 'package:sofra_client/features/checkout/data/delivery_location.dart';

/// Test-only catalog seam. All results are supplied by each test; nothing in
/// `lib/` contains demo or fixture data.
class FakeCatalogRepository implements CatalogRepository {
  FakeCatalogRepository({
    this.results = const [],
    this.statusResponse,
  });

  final List<CatalogSearchResult> results;
  BranchServiceStatus? statusResponse;
  final List<String> queries = [];
  final List<CatalogSearchFilters> filterCalls = [];
  final List<String> branchIds = [];
  Object? branchStatusError;

  @override
  Future<List<CatalogSearchResult>> search(
    String query, {
    CatalogSearchFilters filters = const CatalogSearchFilters(),
  }) async {
    queries.add(query);
    filterCalls.add(filters);
    return results;
  }

  @override
  Future<BranchServiceStatus> branchStatus(String branchId) async {
    branchIds.add(branchId);
    if (branchStatusError != null) throw branchStatusError!;
    return statusResponse ??
        BranchServiceStatus(
          branchId: branchId,
          isOpen: true,
          isTemporarilyClosed: false,
          acceptsOrders: true,
          source: 'test',
          checkedAt: '2026-11-25T00:00:00Z',
        );
  }

  @override
  void dispose() {}
}

/// Configurable auth seam for view-model and widget tests.
class StubAuthRepository implements AuthRepository {
  StubAuthRepository({
    this.onLogin,
    this.onRefresh,
    this.onMe,
    this.onRegister,
    this.onVerifyPhone,
    this.onResendOtp,
    this.onVerifyMfa,
    this.onLogout,
  });

  Future<AuthSession> Function({
    required String phone,
    required String password,
  })?
  onLogin;
  Future<AuthSession> Function({
    required String username,
    required String password,
  })?
  onLoginCourier;
  Future<AuthSession> Function(String refreshToken)? onRefresh;
  Future<AuthProfile> Function()? onMe;
  Future<void> Function({required String phone, required String password})?
  onRegister;
  Future<AuthProfile> Function({required String phone, required String code})?
  onVerifyPhone;
  Future<void> Function({required String phone, String purpose})? onResendOtp;
  Future<AuthSession> Function({
    required String challengeToken,
    required String code,
  })?
  onVerifyMfa;
  Future<void> Function(String? refreshToken)? onLogout;

  int logins = 0;
  int courierLogins = 0;
  int refreshes = 0;
  int registrations = 0;
  int verifications = 0;
  int resends = 0;
  int mfaVerifications = 0;
  int logouts = 0;
  String? lastLogoutToken;

  static AuthException _notConfigured() =>
      const AuthException(AuthFailure.http);

  @override
  Future<AuthSession> login({
    required String phone,
    required String password,
  }) async {
    logins++;
    if (onLogin == null) throw _notConfigured();
    return onLogin!(phone: phone, password: password);
  }

  @override
  Future<AuthSession> loginCourier({
    required String username,
    required String password,
  }) async {
    courierLogins++;
    if (onLoginCourier == null) throw _notConfigured();
    return onLoginCourier!(username: username, password: password);
  }

  @override
  Future<AuthSession> refresh(String refreshToken) async {
    refreshes++;
    if (onRefresh == null) throw _notConfigured();
    return onRefresh!(refreshToken);
  }

  @override
  Future<AuthProfile> me() async {
    if (onMe == null) throw _notConfigured();
    return onMe!();
  }

  @override
  Future<void> register({
    required String phone,
    required String password,
  }) async {
    registrations++;
    if (onRegister == null) throw _notConfigured();
    await onRegister!(phone: phone, password: password);
  }

  @override
  Future<AuthProfile> verifyPhone({
    required String phone,
    required String code,
  }) async {
    verifications++;
    if (onVerifyPhone == null) throw _notConfigured();
    return onVerifyPhone!(phone: phone, code: code);
  }

  @override
  Future<void> resendOtp({
    required String phone,
    String purpose = 'registration',
  }) async {
    resends++;
    if (onResendOtp == null) throw _notConfigured();
    await onResendOtp!(phone: phone, purpose: purpose);
  }

  @override
  Future<AuthSession> verifyMfa({
    required String challengeToken,
    required String code,
  }) async {
    mfaVerifications++;
    if (onVerifyMfa == null) throw _notConfigured();
    return onVerifyMfa!(challengeToken: challengeToken, code: code);
  }

  @override
  Future<void> logout({String? refreshToken}) async {
    logouts++;
    lastLogoutToken = refreshToken;
    if (onLogout == null) return;
    await onLogout!(refreshToken);
  }

  @override
  void dispose() {}
}

class FakeAssistantRepository implements AssistantRepository {
  FakeAssistantRepository({this.answer = 'رد المساعد'});

  final String answer;
  final List<String?> capabilityTokens = [];
  final List<String> chatTokens = [];
  final List<List<Map<String, String>>> histories = [];
  int rejectWith401 = 0;
  bool disposed = false;

  @override
  Future<AssistantCapabilities> capabilities({String? accessToken}) async {
    capabilityTokens.add(accessToken);
    return AssistantCapabilities(tools: true, chat: accessToken != null);
  }

  @override
  Stream<String> chatStream({
    required String message,
    required List<Map<String, String>> history,
    String? accessToken,
  }) async* {
    final result = await chat(
      message: message,
      history: history,
      accessToken: accessToken,
    );
    yield result.answer;
  }

  @override
  Future<AssistantChatResult> chat({
    required String message,
    required List<Map<String, String>> history,
    String? accessToken,
  }) async {
    chatTokens.add(accessToken ?? '');
    histories.add(List.unmodifiable(history));
    if (rejectWith401 > 0) {
      rejectWith401--;
      throw const AssistantApiException(
        AssistantApiFailure.http,
        statusCode: 401,
      );
    }
    return AssistantChatResult(answer: answer, toolsUsed: const []);
  }

  @override
  void dispose() => disposed = true;
}

class MemoryTokenStorage implements TokenStorage {
  Map<String, dynamic>? value;

  @override
  Future<Map<String, dynamic>?> read() async => value;

  @override
  Future<void> write(Map<String, dynamic> session) async => value = session;

  @override
  Future<void> clear() async => value = null;
}

class MemoryDeliveryLocationStore implements DeliveryLocationStore {
  SavedDeliveryLocation? value;

  @override
  Future<SavedDeliveryLocation?> read() async => value;

  @override
  Future<void> save(SavedDeliveryLocation location) async => value = location;

  @override
  Future<void> clear() async => value = null;
}

AuthSession testSession(String accessToken) => AuthSession(
  accessToken: accessToken,
  refreshToken: 'refresh-$accessToken',
  expiresIn: 120,
  sessionId: '11111111-1111-1111-1111-111111111111',
);

AuthProfile testProfile() => const AuthProfile(
  id: 'u1',
  phone: '+962790000001',
  status: 'active',
  globalRole: 'customer',
  phoneVerified: true,
);
