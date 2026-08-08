/**
 * The web app's view of the domain.
 *
 * Everything is re-exported from the shared package so the API contract has one
 * home; add UI-only types here, never duplicates of the wire format.
 */

export * from "@tesseract/shared-types";

export interface FilterState {
  eventId?: string;
  sessionId?: string;
  platform?: string;
  sentiment?: string;
  language?: string;
  author?: string;
  topicId?: string;
  query?: string;
  start?: string;
  end?: string;
  includeSpam?: boolean;
}
