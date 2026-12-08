-- Increment 5b: operating without a journalist (technical-discovery §10). The mode a version was written under decides
-- what the article says about contact with the people involved, so it is stored with the version rather than read from
-- the policy at render time. Versions written before this migration were written in journalist mode.

ALTER TABLE story_version ADD COLUMN verification_mode text NOT NULL DEFAULT 'journalist'
    CHECK (verification_mode IN ('journalist', 'no_journalist'));
ALTER TABLE research_run ADD COLUMN verification_mode text NOT NULL DEFAULT 'journalist'
    CHECK (verification_mode IN ('journalist', 'no_journalist'));
