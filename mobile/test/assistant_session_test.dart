import 'package:flutter_test/flutter_test.dart';
import 'package:sofra_client/features/auth/data/auth_repository.dart';
import 'package:sofra_client/features/chat/view_models/chat_view_model.dart';
import 'package:sofra_client/features/checkout/data/location_source.dart';

import 'support/fakes.dart';

({
  ChatViewModel model,
  FakeAssistantRepository assistant,
  StubAuthRepository auth,
  SessionController session,
})
_build() {
  final session = SessionController(
    storage: MemoryTokenStorage(),
    autoRefresh: false,
  );
  var loginCount = 0;
  var refreshCount = 0;
  final auth = StubAuthRepository(
    onLogin: ({required phone, required password}) async {
      loginCount++;
      final next = testSession('access-$loginCount');
      session.setSession(next);
      return next;
    },
    onRefresh: (refreshToken) async {
      refreshCount++;
      final next = testSession('refreshed-$refreshCount');
      session.setSession(next);
      return next;
    },
  );
  session.setRepository(auth);
  final assistant = FakeAssistantRepository();
  final model = ChatViewModel(
    FakeCatalogRepository(),
    assistantRepository: assistant,
    auth: auth,
    session: session,
    location: const FixedLocationSource(
      GeoFix(latitude: 31.95, longitude: 35.91),
      isDeviceLocation: true,
    ),
    deliveryLocationStore: MemoryDeliveryLocationStore(),
    pollingEnabled: false,
  );
  return (model: model, assistant: assistant, auth: auth, session: session);
}

void main() {
  test('signing in from the chat enables the assistant immediately', () async {
    final ctx = _build();

    await ctx.model.send('بدي برجر');
    expect(ctx.assistant.chatTokens, isEmpty, reason: 'no session yet');

    expect(await ctx.model.signIn('+962790000000', 'secret'), isNull);
    expect(ctx.model.assistantAvailable, isTrue);

    await ctx.model.send('بدي برجر');
    expect(ctx.assistant.chatTokens, ['access-1']);
    expect(ctx.session.session?.accessToken, 'access-1');
  });

  test('an expired token is refreshed once and the message is retried', () async {
    final ctx = _build();
    await ctx.model.signIn('+962790000000', 'secret');
    ctx.assistant.rejectWith401 = 1;

    await ctx.model.send('وين طلبي');

    expect(ctx.assistant.chatTokens, ['access-1', 'refreshed-1']);
    expect(ctx.auth.refreshes, 1);
    expect(ctx.session.session?.accessToken, 'refreshed-1');
  });

  test('a second 401 is not retried forever', () async {
    final ctx = _build();
    await ctx.model.signIn('+962790000000', 'secret');
    ctx.assistant.rejectWith401 = 2;

    await ctx.model.send('وين طلبي');

    // First attempt + one retry after refresh, then the catalog fallback.
    expect(ctx.assistant.chatTokens, ['access-1', 'refreshed-1']);
    expect(ctx.model.isSending, isFalse);
  });

  test('signing out stops using the assistant and later sign-in works again', () async {
    final ctx = _build();
    await ctx.model.signIn('+962790000000', 'secret');
    await ctx.model.send('مرحبا');
    expect(ctx.assistant.chatTokens, ['access-1']);

    await ctx.model.signOut();
    await ctx.model.send('مرحبا');
    expect(ctx.assistant.chatTokens, ['access-1']);

    await ctx.model.signIn('+962790000000', 'secret');
    await ctx.model.send('مرحبا');
    expect(ctx.assistant.chatTokens, ['access-1', 'access-2']);
  });

  test('sign-in clears stale conversation and assistant history', () async {
    final ctx = _build();
    await ctx.model.send('بدي برجر');

    await ctx.model.signIn('+962790000000', 'secret');
    await ctx.model.send('وين طلبي');

    final texts = ctx.model.entries.map((entry) => entry.text).toList();
    expect(texts, isNot(contains('بدي برجر')));
    expect(texts, contains('تم تسجيل الدخول. يمكنك الآن تأكيد الطلب ومتابعته.'));
    expect(ctx.assistant.histories.single, isEmpty);
    await ctx.model.send('وكمان');
    expect(
      ctx.assistant.histories.last.map((message) => message['content']),
      contains('رد المساعد'),
    );
  });
}
