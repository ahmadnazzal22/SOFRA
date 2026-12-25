import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';
import 'package:google_fonts/google_fonts.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../data/auth_models.dart';
import '../data/auth_repository.dart';
import 'auth_error_text.dart';

/// Where a signed-in account belongs.
///
/// Couriers are staff, not customers: their `global_role` decides the home
/// screen, otherwise they would land in the customer chat and never see their
/// deliveries. Exposed for the routing test.
String homeRouteForRole(String? globalRole) =>
    globalRole == 'courier' ? '/courier' : '/chat';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key});

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _phoneController = TextEditingController();
  final _passwordController = TextEditingController();
  bool _loading = false;
  String? _error;

  @override
  void dispose() {
    _phoneController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final l10n = AppLocalizations.of(context);
    final repository = context.read<AuthRepository>();
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final result = await repository.login(
        phone: _phoneController.text,
        password: _passwordController.text,
      );
      if (!mounted) return;
      switch (result) {
        case LoginAuthenticated():
          await _goHome(repository);
        case final LoginMfaRequired challenge:
          context.push('/mfa', extra: challenge);
      }
    } on AuthException catch (error) {
      if (!mounted) return;
      setState(() => _error = authErrorText(l10n, error));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  /// Routes to the courier dashboard or the customer chat.
  ///
  /// A failed `/auth/me` must not turn a successful login into an error: the
  /// session is already usable, so the customer home is the safe fallback.
  Future<void> _goHome(AuthRepository repository) async {
    String? role;
    try {
      role = (await repository.session.fetchMe()).globalRole;
    } on AuthException {
      role = null;
    }
    if (!mounted) return;
    context.go(homeRouteForRole(role));
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topCenter,
            end: Alignment.bottomCenter,
            colors: [SofraColors.cream, SofraColors.surface],
          ),
        ),
        child: SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                const SizedBox(height: 12),
                _Header(title: l10n.login, subtitle: l10n.appTagline),
                const SizedBox(height: 36),
                Container(
                  padding: const EdgeInsets.all(24),
                  decoration: SofraDecorations.warmCard,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      TextField(
                        controller: _phoneController,
                        keyboardType: TextInputType.phone,
                        decoration: InputDecoration(
                          labelText: l10n.phone,
                          prefixIcon: const Icon(Icons.phone_outlined),
                        ),
                      ),
                      const SizedBox(height: 16),
                      TextField(
                        controller: _passwordController,
                        obscureText: true,
                        decoration: InputDecoration(
                          labelText: l10n.password,
                          prefixIcon: const Icon(Icons.lock_outline),
                        ),
                        onSubmitted: (_) {
                          if (!_loading) _submit();
                        },
                      ),
                      if (_error != null) ...[
                        const SizedBox(height: 16),
                        Text(
                          _error!,
                          key: const Key('login-error'),
                          style: GoogleFonts.cairo(
                            color: SofraColors.danger,
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ],
                      const SizedBox(height: 24),
                      FilledButton(
                        onPressed: _loading ? null : _submit,
                        child: _loading
                            ? const SizedBox(
                                height: 20,
                                width: 20,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                  color: SofraColors.surface,
                                ),
                              )
                            : Text(l10n.login),
                      ),
                    ],
                  ),
                ),
                const SizedBox(height: 20),
                Center(
                  child: Text(
                    l10n.register,
                    style: GoogleFonts.cairo(
                      color: SofraColors.forest,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                const SizedBox(height: 8),
                TextButton(
                  onPressed: () => context.go('/register'),
                  child: Text(l10n.register),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _Header extends StatelessWidget {
  const _Header({required this.title, required this.subtitle});
  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Container(
          width: 72,
          height: 72,
          decoration: BoxDecoration(
            gradient: const LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: [SofraColors.forest, SofraColors.forestLight],
            ),
            borderRadius: BorderRadius.circular(24),
            boxShadow: SofraDecorations.softShadow,
          ),
          child: const Icon(
            Icons.restaurant_menu_rounded,
            color: SofraColors.surface,
            size: 34,
          ),
        ),
        const SizedBox(height: 16),
        Text(
          title,
          style: Theme.of(context).textTheme.headlineLarge,
          textAlign: TextAlign.center,
        ),
        const SizedBox(height: 6),
        Text(
          subtitle,
          style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                color: SofraColors.muted,
              ),
          textAlign: TextAlign.center,
        ),
      ],
    );
  }
}
