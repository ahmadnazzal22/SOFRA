import '../../../l10n/app_localizations.dart';
import '../data/auth_models.dart';

/// Maps a backend failure onto a localized, user-facing sentence.
///
/// Raw backend `detail` strings are never shown: they are stable enough for
/// diagnostics but not localized, and some of them (rate limiting, account
/// state) leak implementation detail.
String authErrorText(AppLocalizations l10n, AuthException error) {
  switch (error.failure) {
    case AuthFailure.invalidCredentials:
      return l10n.invalidPhoneOrPassword;
    case AuthFailure.invalidCode:
    case AuthFailure.expiredChallenge:
      return l10n.invalidOrExpiredCode;
    case AuthFailure.unauthenticated:
      return l10n.sessionExpired;
    case AuthFailure.rateLimited:
      return l10n.authRateLimited;
    case AuthFailure.validation:
      return l10n.invalidPhone;
    case AuthFailure.network:
    case AuthFailure.timeout:
      return l10n.authNetworkError;
    case AuthFailure.server:
    case AuthFailure.malformedResponse:
      return l10n.authUnexpectedError;
  }
}
