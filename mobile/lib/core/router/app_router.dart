import 'dart:async';

import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../features/auth/data/auth_models.dart';
import '../../features/auth/presentation/login_screen.dart';
import '../../features/auth/presentation/mfa_screen.dart';
import '../../features/auth/presentation/register_screen.dart';
import '../../features/auth/presentation/verify_phone_screen.dart';
import '../../features/chat/data/catalog_repository.dart';
import '../../features/chat/data/assistant_repository.dart';
import '../../features/chat/data/draft_store.dart';
import '../../features/chat/data/speech_adapters.dart';
import '../../features/chat/models/chat_entry.dart';
import '../../features/chat/presentation/chat_screen.dart';
import '../../features/chat/view_models/chat_view_model.dart';
import '../../features/courier/models/courier_models.dart';
import '../../features/courier/presentation/courier_dashboard_screen.dart';
import '../../features/courier/presentation/courier_delivery_screen.dart';
import '../../features/location/presentation/location_screen.dart';
import '../../features/orders/models/order_models.dart';
import '../../features/orders/presentation/cart_screen.dart';
import '../../features/orders/presentation/checkout_screen.dart';
import '../../features/orders/presentation/order_result_screen.dart';
import '../../features/orders/presentation/order_tracking_screen.dart';
import '../../features/orders/presentation/orders_screen.dart';
import '../../features/orders/presentation/payment_screen.dart';
import '../../features/profile/presentation/profile_screen.dart';
import '../../features/welcome/presentation/welcome_screen.dart';

GoRouter buildRouter({String initialLocation = '/welcome'}) {
  return GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: '/welcome',
        builder: (context, state) => const WelcomeScreen(),
      ),
      GoRoute(path: '/login', builder: (context, state) => const LoginScreen()),
      GoRoute(
        path: '/register',
        builder: (context, state) => const RegisterScreen(),
      ),
      GoRoute(
        path: '/verify-phone',
        builder: (context, state) {
          final phone = state.extra;
          if (phone is! String || phone.isEmpty) {
            return const LoginScreen();
          }
          return VerifyPhoneScreen(phone: phone);
        },
      ),
      GoRoute(
        path: '/mfa',
        builder: (context, state) {
          final challenge = state.extra;
          if (challenge is! LoginMfaRequired) {
            return const LoginScreen();
          }
          return MfaScreen(challenge: challenge);
        },
      ),
      GoRoute(
        path: '/chat',
        builder: (context, state) {
          final repository = context.read<CatalogRepository>();
          DraftStore? draftStore;
          try {
            draftStore = context.read<DraftStore>();
          } catch (_) {}
          SpeechInputAdapter? speechInput;
          SpeechOutputAdapter? speechOutput;
          try {
            speechInput = context.read<SpeechInputAdapter>();
          } catch (_) {}
          try {
            speechOutput = context.read<SpeechOutputAdapter>();
          } catch (_) {}
          AssistantRepository? assistantRepository;
          try {
            assistantRepository = context.read<AssistantRepository>();
          } catch (_) {}
          final viewModel = ChatViewModel(
            repository,
            store: draftStore,
            assistantRepository: assistantRepository,
          );
          unawaited(viewModel.restoreDraft());
          unawaited(viewModel.restoreConversation());
          return ChangeNotifierProvider<ChatViewModel>(
            create: (_) => viewModel,
            child: ChatScreen(
              speechInput: speechInput,
              speechOutput: speechOutput,
            ),
          );
        },
      ),
      GoRoute(
        path: '/courier',
        builder: (context, state) => const CourierDashboardScreen(),
      ),
      GoRoute(
        path: '/courier/delivery',
        builder: (context, state) {
          final extra = state.extra;
          if (extra is! CourierDelivery) {
            return const CourierDashboardScreen();
          }
          return CourierDeliveryScreen(delivery: extra);
        },
      ),
      GoRoute(
        path: '/location',
        builder: (context, state) => const LocationScreen(),
      ),
      GoRoute(
        path: '/profile',
        builder: (context, state) => const ProfileScreen(),
      ),
      GoRoute(path: '/cart', builder: (context, state) => const CartScreen()),
      GoRoute(
        path: '/checkout',
        builder: (context, state) {
          final extra = state.extra;
          if (extra is CheckoutArgs && extra.lines.isNotEmpty) {
            return CheckoutScreen(
              lines: extra.lines,
              useAssistantConfirmation: extra.useAssistantConfirmation,
              conversationId: extra.conversationId,
            );
          }
          if (extra is! List<DraftOrderLine> || extra.isEmpty) {
            return const CartScreen();
          }
          return CheckoutScreen(lines: extra);
        },
      ),
      GoRoute(
        path: '/payment',
        builder: (context, state) {
          final extra = state.extra;
          if (extra is! PaymentArgs) return const OrdersScreen();
          return PaymentScreen(args: extra);
        },
      ),
      GoRoute(
        path: '/order-result',
        builder: (context, state) {
          final extra = state.extra;
          if (extra is! CustomerOrder) return const OrdersScreen();
          return OrderResultScreen(order: extra);
        },
      ),
      GoRoute(
        path: '/orders',
        builder: (context, state) => const OrdersScreen(),
      ),
      GoRoute(
        path: '/orders/track',
        builder: (context, state) {
          final extra = state.extra;
          if (extra is! CustomerOrder) return const OrdersScreen();
          return OrderTrackingScreen(
            orderId: extra.id,
            initialOrder: extra,
          );
        },
      ),
    ],
  );
}
