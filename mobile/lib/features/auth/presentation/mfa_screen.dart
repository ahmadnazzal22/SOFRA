import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:go_router/go_router.dart';
import 'package:provider/provider.dart';

import '../../../core/theme/sofra_theme.dart';
import '../../../l10n/app_localizations.dart';
import '../data/auth_models.dart';
import '../data/auth_repository.dart';
import 'auth_error_text.dart';

/// Step 2 of login for accounts with MFA enabled.
///
/// The challenge token is short-lived (300 s) and single-use; an expired or
/// already-verified token yields a 401 that maps to [AuthFailure.expiredChallenge].
class MfaScreen extends StatefulWidget {
  const MfaScreen({super.key, required this.challenge});

  final LoginMfaRequired challenge;

  @override
  State<MfaScreen> createState() => _MfaScreenState();
}

class _MfaScreenState extends State<MfaScreen> {
  final _codeController = TextEditingController();
  bool _verifying = false;
  String? _error;

  @override
  void dispose() {
    _codeController.dispose();
    super.dispose();
  }

  Future<void> _verify() async {
    final l10n = AppLocalizations.of(context);
    final repository = context.read<AuthRepository>();
    setState(() {
      _verifying = true;
      _error = null;
    });
    try {
      await repository.verifyMfa(
        challengeToken: widget.challenge.challengeToken,
        code: _codeController.text,
      );
      if (!mounted) return;
      context.go('/chat');
    } on AuthException catch (error) {
      if (!mounted) return;
      setState(() => _error = authErrorText(l10n, error));
    } finally {
      if (mounted) setState(() => _verifying = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final l10n = AppLocalizations.of(context);
    return Scaffold(
      appBar: AppBar(title: Text(l10n.mfaTitle)),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Text(
                l10n.mfaSubtitle,
                style: Theme.of(context).textTheme.bodyMedium,
              ),
              const SizedBox(height: 24),
              TextField(
                controller: _codeController,
                keyboardType: TextInputType.number,
                autofillHints: const [AutofillHints.oneTimeCode],
                inputFormatters: [
                  FilteringTextInputFormatter.digitsOnly,
                  LengthLimitingTextInputFormatter(6),
                ],
                textDirection: TextDirection.ltr,
                onChanged: (_) => setState(() {}),
                decoration: InputDecoration(
                  labelText: l10n.otpCode,
                  prefixIcon: const Icon(Icons.verified_user_outlined),
                ),
              ),
              if (_error != null) ...[
                const SizedBox(height: 16),
                Text(
                  _error!,
                  key: const Key('mfa-error'),
                  style: TextStyle(
                    color: SofraColors.danger,
                    fontSize: 13,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
              const SizedBox(height: 24),
              FilledButton(
                onPressed:
                    _verifying || _codeController.text.length != 6 ? null : _verify,
                child: _verifying
                    ? const SizedBox(
                        height: 20,
                        width: 20,
                        child: CircularProgressIndicator(
                          strokeWidth: 2,
                          color: SofraColors.surface,
                        ),
                      )
                    : Text(l10n.confirm),
              ),
              const SizedBox(height: 8),
              TextButton(
                onPressed: () => context.go('/login'),
                child: Text(l10n.login),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
