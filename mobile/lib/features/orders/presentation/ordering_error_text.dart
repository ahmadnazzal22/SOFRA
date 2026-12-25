import '../../../l10n/app_localizations.dart';
import '../data/ordering_repository.dart';
import '../../chat/data/assistant_repository.dart';

String orderingErrorText(AppLocalizations l10n, Object error) {
  if (error is AssistantException) {
    return switch (error.failure) {
      AssistantFailure.network ||
      AssistantFailure.timeout => l10n.orderErrorNetwork,
      AssistantFailure.unauthorized => l10n.orderErrorSession,
      AssistantFailure.conflict => l10n.orderErrorConflict,
      AssistantFailure.validation =>
        error.message ?? l10n.orderErrorGeneric,
      AssistantFailure.rateLimited ||
      AssistantFailure.unavailable ||
      AssistantFailure.server ||
      AssistantFailure.malformedResponse => l10n.orderErrorGeneric,
    };
  }
  if (error is! OrderingException) return l10n.orderErrorGeneric;
  return switch (error.failure) {
    OrderingFailure.network || OrderingFailure.timeout => l10n.orderErrorNetwork,
    OrderingFailure.unauthorized ||
    OrderingFailure.forbidden => l10n.orderErrorSession,
    OrderingFailure.conflict => l10n.orderErrorConflict,
    OrderingFailure.validation => error.message ?? l10n.orderErrorGeneric,
    OrderingFailure.paymentUnavailable ||
    OrderingFailure.server ||
    OrderingFailure.notFound ||
    OrderingFailure.malformedResponse => l10n.orderErrorGeneric,
  };
}

String orderStatusText(AppLocalizations l10n, String status) => switch (status) {
      'pending' => l10n.statusPending,
      'accepted' => l10n.statusAccepted,
      'preparing' => l10n.statusPreparing,
      'ready' => l10n.statusReady,
      'out_for_delivery' => l10n.statusOutForDelivery,
      'delivered' => l10n.statusDelivered,
      'rejected' => l10n.statusRejected,
      'cancelled' => l10n.statusCancelled,
      _ => status,
    };

String deliveryStatusText(AppLocalizations l10n, String status) =>
    switch (status) {
      'awaiting_courier' => l10n.statusPending,
      'assigned' => l10n.statusAssigned,
      'heading_to_restaurant' => l10n.statusAccepted,
      'picked_up' => l10n.statusPickedUp,
      'heading_to_customer' => l10n.statusHeadingToCustomer,
      'delivered' => l10n.statusDelivered,
      'failed' => l10n.statusFailed,
      'cancelled' => l10n.statusCancelled,
      _ => status,
    };

String paymentStatusText(AppLocalizations l10n, String status) =>
    switch (status) {
      'paid' => l10n.paymentStatusPaid,
      'pending' => l10n.paymentStatusPending,
      'failed' => l10n.paymentStatusFailed,
      'refunded' => l10n.paymentStatusRefunded,
      _ => l10n.paymentStatusUnpaid,
    };
