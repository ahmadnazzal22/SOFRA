import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_localizations/flutter_localizations.dart';
import 'package:provider/provider.dart';

import 'features/auth/data/auth_repository.dart';
import 'features/chat/data/assistant_repository.dart';
import 'features/chat/data/catalog_repository.dart';
import 'features/chat/data/speech_adapters.dart';
import 'features/chat/presentation/chat_screen.dart';
import 'features/chat/view_models/chat_view_model.dart';
import 'features/checkout/data/address_search.dart';
import 'features/checkout/data/checkout_repository.dart';
import 'features/checkout/data/delivery_location.dart';
import 'features/checkout/data/location_source.dart';
import 'features/checkout/data/orders_repository.dart';
import 'features/courier/data/courier_repository.dart';

const String _apiBaseUrl = String.fromEnvironment(
  'SOFRA_API_BASE_URL',
  defaultValue: 'http://10.0.2.2:8002',
);

/// Build-time surface selector: 'customer' (default) keeps the chat-first
/// app; 'courier' opens courier sign-in directly for the courier web build.
const String _surface = String.fromEnvironment(
  'SOFRA_SURFACE',
  defaultValue: 'customer',
);

/// Simulation builds may opt into the fixed Zarqa test point explicitly. The
/// default is the device's real position: no checkout flow falls back to fixed
/// coordinates silently.
const bool _useTestLocation = bool.fromEnvironment('SOFRA_USE_TEST_LOCATION');

LocationSource _defaultLocationSource() => _useTestLocation
    ? const ConfiguredLocationSource()
    : const DeviceLocationSource();

class SofraApp extends StatelessWidget {
  const SofraApp({
    super.key,
    this.repository,
    this.speechInput,
    this.speechOutput,
    this.session,
    this.checkout,
    this.orders,
    this.auth,
    this.location,
    this.assistantRepository,
    this.deliveryLocationStore,
    this.clock,
    this.pollingEnabled = true,
    this.courierRepository,
    this.addressSearchRepository,
  });

  final CatalogRepository? repository;
  final SpeechInputAdapter? speechInput;
  final SpeechOutputAdapter? speechOutput;
  final SessionController? session;
  final CheckoutRepository? checkout;
  final OrdersRepository? orders;
  final AuthRepository? auth;
  final LocationSource? location;
  final AssistantRepository? assistantRepository;
  final DeliveryLocationStore? deliveryLocationStore;
  final DateTime Function()? clock;
  final bool pollingEnabled;
  final CourierRepository? courierRepository;
  final AddressSearchRepository? addressSearchRepository;

  @override
  Widget build(BuildContext context) {
    final catalogRepository =
        repository ?? HttpCatalogRepository(baseUrl: _apiBaseUrl);
    final sessionController = session ?? SessionController();
    Future<String?> tokenProvider({bool forceRefresh = false}) =>
        sessionController.token(forceRefresh: forceRefresh);
    final authRepository =
        auth ?? HttpAuthRepository(baseUrl: _apiBaseUrl, session: sessionController);

    final assistant = assistantRepository ??
        HttpAssistantRepository(baseUrl: _apiBaseUrl);

    return ChangeNotifierProvider(
      create: (_) {
        final model = ChatViewModel(
          catalogRepository,
          assistantRepository: assistant,
          checkout:
              checkout ??
              CheckoutRepository(baseUrl: _apiBaseUrl, token: tokenProvider),
          orders:
              orders ??
              OrdersRepository(baseUrl: _apiBaseUrl, token: tokenProvider),
          auth: authRepository,
          session: sessionController,
          location: location ?? _defaultLocationSource(),
          deliveryLocationStore: deliveryLocationStore,
          clock: clock,
          pollingEnabled: pollingEnabled,
        );
        // Restore the persisted session/location and probe the assistant once
        // for the lifetime of the app, not on every screen rebuild.
        unawaited(model.restore());
        return model;
      },
      child: MaterialApp(
        title: 'SOFRA',
        debugShowCheckedModeBanner: false,
        locale: const Locale('ar', 'JO'),
        supportedLocales: const [Locale('ar', 'JO'), Locale('en')],
        localizationsDelegates: GlobalMaterialLocalizations.delegates,
        theme: ThemeData(
          useMaterial3: true,
          colorScheme: ColorScheme.fromSeed(
            seedColor: const Color(0xFF31594D),
            surface: const Color(0xFFFFFCF6),
          ),
          scaffoldBackgroundColor: const Color(0xFFF4F3EB),
          appBarTheme: const AppBarTheme(
            backgroundColor: Color(0xFFF4F3EB),
            surfaceTintColor: Colors.transparent,
          ),
          inputDecorationTheme: InputDecorationTheme(
            filled: true,
            fillColor: const Color(0xFFFFFCF6),
            contentPadding: const EdgeInsets.symmetric(
              horizontal: 18,
              vertical: 14,
            ),
            border: OutlineInputBorder(
              borderRadius: BorderRadius.circular(26),
              borderSide: BorderSide.none,
            ),
          ),
        ),
        builder: (context, child) => Directionality(
          textDirection: TextDirection.rtl,
          child: child ?? const SizedBox.shrink(),
        ),
        home: ChatScreen(
          speechInput: speechInput,
          speechOutput: speechOutput,
          courierSurface: _surface == 'courier',
          courierRepository: courierRepository ??
              CourierRepository(baseUrl: _apiBaseUrl, token: tokenProvider),
          addressSearch: addressSearchRepository ??
              AddressSearchRepository(baseUrl: _apiBaseUrl, token: tokenProvider),
        ),
      ),
    );
  }
}
