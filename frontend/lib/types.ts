export type EvidenceType =
  | "professional"
  | "training"
  | "homelab_project"
  | "transferable"
  | "not_demonstrated";

export const EVIDENCE: { value: EvidenceType; label: string; help: string }[] = [
  { value: "professional", label: "Professional", help: "Paid or employed work" },
  { value: "homelab_project", label: "Homelab / project", help: "Personal, homelab or portfolio work" },
  { value: "training", label: "Training", help: "Courses, study, certification prep" },
  { value: "transferable", label: "Transferable", help: "Skills from adjacent work" },
  { value: "not_demonstrated", label: "Not demonstrated", help: "Listed but unproven. Never exported" },
];

export type EntryKind = "experience" | "project" | "education" | "certification";
export const ENTRY_KINDS: EntryKind[] = ["experience", "project", "education", "certification"];

export interface Bullet { id: string; text: string; evidence_type: EvidenceType | null }
export interface Entry {
  id: string;
  kind: EntryKind;
  title: string | null;
  organization: string | null;
  location: string | null;
  start_date: string | null;
  end_date: string | null;
  is_current: boolean;
  evidence_type: EvidenceType | null;
  bullets: Bullet[];
}
export interface Skill {
  id: string;
  name: string;
  category: string | null;
  evidence_type: EvidenceType | null;
  years_used: number | null;
  last_used: string | null;
}
export interface Contact {
  name: string | null;
  email: string | null;
  phone: string | null;
  location: string | null;
  links: string[];
}
export interface ProfileData { contact: Contact; summary: string | null; entries: Entry[]; skills: Skill[] }

export interface User { id: string; email: string }
export interface UploadOut {
  id: string;
  filename: string;
  status: string;
  size_bytes: number;
  created_at: string;
  error: string | null;
  parsed: ProfileData | null;
}
export interface VersionOut {
  version: number;
  confirmed_at: string;
  source_upload_id: string | null;
  profile: ProfileData;
}
export interface VersionSummary { version: number; confirmed_at: string }

export type Category = "skill" | "responsibility" | "seniority" | "qualification" | "domain" | "practical";
export const CATEGORIES: Category[] = ["skill", "responsibility", "seniority", "qualification", "domain", "practical"];
export type Kind = "mandatory" | "preferred";
export type WorkArrangement = "remote" | "hybrid" | "onsite";

export interface RequirementOut {
  id: string;
  text: string;
  kind: Kind;
  category: Category;
  normalized_skill: string | null;
  min_years: number | null;
}
export interface JobOut {
  id: string;
  status: string;
  title: string | null;
  company: string | null;
  location: string | null;
  country: string | null;
  work_arrangement: WorkArrangement | null;
  salary_min: number | null;
  salary_max: number | null;
  currency: string | null;
  years_required: number | null;
  employment_type: string | null;
  source_type: string;
  source_url: string | null;
  imported_at: string;
  last_verified_at: string;
  error: string | null;
  requirements: RequirementOut[];
  raw_text?: string;
}

export interface EvidenceRef { kind: string; id: string; label: string; evidence_type: string | null }
export interface RequirementResult {
  requirement_id: string;
  text: string;
  kind: string;
  category: string;
  status: "met" | "partial" | "missing" | "not_applicable";
  credit: number;
  explanation: string;
  evidence: EvidenceRef[];
}
export interface CategoryScore {
  category: string;
  weight: number;
  included: boolean;
  score: number | null;
  reason: string | null;
}
export interface GapFlag { requirement_id: string; text: string; kind: string; status: string }
export interface MatchResult {
  algorithm_version: string;
  overall_score: number | null;
  band: string;
  categories: CategoryScore[];
  results: RequirementResult[];
  flagged_gaps: GapFlag[];
  professional_years: number | null;
  notes: string[];
  disclaimer: string;
}
export interface MatchOut {
  id: string;
  job_id: string;
  profile_version: number;
  as_of: string;
  created_at: string;
  result: MatchResult;
}
export interface MatchSummary {
  id: string;
  profile_version: number;
  overall_score: number | null;
  band: string;
  created_at: string;
}

export interface Issue { code: string; message: string }
export interface Change {
  id: string;
  bullet_id: string;
  entry_id: string;
  original_text: string;
  revised_text: string;
  reason: string;
  evidence: EvidenceRef[];
  validator_status: "passed" | "rejected";
  issues: Issue[];
  warnings: string[];
  user_decision: "pending" | "accepted" | "rejected" | "edited";
  edited_text: string | null;
  asserted_evidence: string | null;
  user_asserted: boolean;
  final_text: string | null;
}
export interface Tailored {
  id: string;
  job_id: string;
  match_id: string | null;
  profile_version: number;
  status: "generating" | "in_review" | "approved" | "failed";
  error: string | null;
  created_at: string;
  approved_at: string | null;
  pending: number;
  changes: Change[];
}
export interface TailoredSummary {
  id: string;
  status: string;
  profile_version: number;
  created_at: string;
  approved_at: string | null;
}
export interface PreviewOut { approved: boolean; ordering_applied: boolean; profile: ProfileData }
export interface ExportOut {
  id: string;
  tailored_id: string;
  format: "docx" | "pdf";
  filename: string;
  size_bytes: number;
  sha256: string;
  created_at: string;
}

export const STAGES = [
  "discovered", "reviewing", "saved", "resume_tailored", "ready_to_apply", "applied",
  "recruiter_contacted", "interview", "offer", "rejected", "withdrawn",
] as const;
export type Stage = (typeof STAGES)[number];
export interface ApplicationOut {
  id: string;
  job: {
    id: string;
    title: string | null;
    company: string | null;
    location: string | null;
    country: string | null;
    source_url: string | null;
    imported_at: string;
  };
  stage: Stage;
  tailored_resume_id: string | null;
  tailored_status: string | null;
  applied_at: string | null;
  contact_name: string | null;
  contact_email: string | null;
  notes: string | null;
  follow_up_at: string | null;
  outcome: string | null;
  created_at: string;
  updated_at: string;
  latest_match: { id: string; overall_score: number | null; band: string; created_at: string } | null;
  events: { from_stage: string | null; to_stage: string; note: string | null; at: string }[] | null;
}
export interface Reminder {
  id: string;
  job_title: string | null;
  company: string | null;
  stage: string;
  follow_up_at: string;
  days_until: number;
  overdue: boolean;
}
export interface Summary { total: number; active: number; by_stage: Record<string, number> }

export interface ScoringConfig {
  weights: Record<string, number>;
  evidence_multipliers: Record<string, number>;
  listing_only_factor: number;
  requirement_weights: Record<string, number>;
  met_threshold: number;
  partial_threshold: number;
  text_overlap_full: number;
  text_overlap_min: number;
  bands: { min_score: number; label: string }[];
  preferences: { countries: string[]; arrangements: string[] };
}
export interface AuditEvent {
  action: string;
  entity_type: string | null;
  entity_id: string | null;
  details: Record<string, unknown>;
  at: string;
}

export interface SourceOut {
  id: string;
  name: string;
  url: string;
  enabled: boolean;
  last_checked_at: string | null;
  last_status: "ok" | "error" | null;
  last_error: string | null;
  consecutive_failures: number;
  new_count: number;
}
export interface PollOut { sources: number; new_items: number; matched: number; errors: string[] }
export interface SearchProfileOut {
  id: string;
  name: string;
  include_any: string[];
  exclude_any: string[];
  max_age_days: number;
  notify: "off" | "instant" | "daily";
  auto_analyse: boolean;
  min_score: number | null;
  enabled: boolean;
}
export interface DiscoveredOut {
  id: string;
  source_id: string;
  title: string;
  company: string | null;
  link: string | null;
  summary: string;
  published_at: string | null;
  first_seen_at: string;
  status: "new" | "dismissed" | "imported";
  job_id: string | null;
  matched_profile_ids: string[];
  score: number | null;
}
export interface NotificationOut {
  id: string;
  kind: string;
  title: string;
  body: string;
  link: string | null;
  created_at: string;
  read: boolean;
}
export interface NotificationSettings { email_alerts: boolean; email_configured: boolean }

export interface DemandRow { skill: string; jobs: number; mandatory_jobs: number; preferred_jobs: number }
export interface RoadmapItem {
  skill: string;
  credit: number;
  evidence_type: string | null;
  evidence: string[];
  demand: { jobs: number; mandatory_jobs: number; preferred_jobs: number };
  status?: "gap" | "partial";
  priority?: number;
  effort_hours?: [number, number];
  lab?: string;
  project?: string;
  certifications?: string[];
  next_step?: string;
  learning?: { status: "todo" | "in_progress" | "done"; notes: string | null } | null;
}
export interface Roadmap {
  profile_required: boolean;
  jobs_analysed: number;
  readiness_percent: number | null;
  demand: DemandRow[];
  items: RoadmapItem[];
  demonstrated: RoadmapItem[];
  disclaimer: string;
}
export interface WeekCount { week_start: string; count: number }
export interface TallyRow { name: string; applications: number; applied: number; interviews: number; offers: number; rejected: number }
export interface Overview {
  jobs_total: number;
  jobs_per_week: WeekCount[];
  matches: { jobs_scored: number; by_band: Record<string, number> };
  applications: {
    total: number;
    applied: number;
    interviews: number;
    offers: number;
    interview_rate: number | null;
    applied_per_week: WeekCount[];
    by_stage: Record<string, number>;
  };
  top_skills: { skill: string; jobs: number; mandatory_jobs: number }[];
  missing_qualifications: { text: string; jobs: number }[];
  by_title: TallyRow[];
  by_source: TallyRow[];
}
export interface LearningOut { skill: string; status: string; notes: string | null; reminder: string | null }

export interface DocIssue { code: string; message: string }
export interface DocOut {
  id: string;
  job_id: string;
  kind: "cover_letter" | "recruiter_message";
  status: "generating" | "draft" | "approved" | "failed";
  text: string | null;
  issues: DocIssue[];
  warnings: string[];
  asserted_evidence: string | null;
  user_asserted: boolean;
  profile_version: number;
  error: string | null;
  created_at: string;
  updated_at: string;
  approved_at: string | null;
}
export interface PrepPoint { text: string; evidence_type: string | null; context: string }
export interface PrepQuestion {
  question: string;
  requirement: string;
  category: string;
  kind: string;
  strength: "met" | "partial" | "missing";
  talking_points: PrepPoint[];
  guidance: string;
}
export interface Prep {
  job: { title: string | null; company: string | null };
  match_id: string;
  profile_version: number;
  questions: PrepQuestion[];
  general: string[];
  ask_them: string[];
  disclaimer: string;
}
