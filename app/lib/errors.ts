import { ApiError } from "./api";
import type { MessageKey } from "./i18n";

/** Map an unknown error to a localized message key. */
export function errorMessageKey(error: unknown): MessageKey {
  if (error instanceof ApiError) {
    if (error.isNetworkError) return "error.network";
    switch (error.status) {
      case 401:
        return "error.unauthorized";
      case 403:
        return "error.forbidden";
      case 404:
        return "error.notFound";
      case 409:
        return "error.conflict";
      case 422:
        return "error.validation";
      default:
        if (error.status >= 500) return "error.server";
    }
  }
  return "error.generic";
}

export function isPermissionDenied(error: unknown): boolean {
  return error instanceof ApiError && error.status === 403;
}

export function isNotFound(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}
