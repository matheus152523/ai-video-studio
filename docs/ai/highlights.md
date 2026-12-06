# Experimental local highlight triage

The desktop can show up to five transcript segments with simple text signals: question punctuation, emphasis punctuation, and a small list of hook phrases in Portuguese, English, and Spanish. Selecting a suggestion copies that segment's timestamp range into the manual trim controls.

This is a transparent local heuristic, not a trained AI model, engagement prediction, or claim that a segment will perform well. Punctuation and phrase lists miss context, humor, speaker intent, and language variation. Review the surrounding video and adjust the range before rendering.

The analysis runs in the desktop UI against transcript text already stored locally. It makes no network request and does not alter the transcript, source video, or saved project data. Empty results mean no configured text signal matched; they do not mean the video contains no useful moments.

This is a first review aid. Contextual ranking, visual/audio analysis, and quality evaluation need separate design and representative tests before they can be described as AI-generated suggestions.
