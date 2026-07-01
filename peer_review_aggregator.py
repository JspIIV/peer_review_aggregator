# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

from genlayer import *
import json

MIN_REVIEWS_TO_FINALIZE = 3


class PeerReviewAggregator(gl.Contract):
    papers: TreeMap[str, str]
    paper_count: bigint
    reviews: TreeMap[str, str]
    review_count: bigint
    paper_review_ids: TreeMap[str, str]

    def __init__(self) -> None:
        self.paper_count = bigint(0)
        self.review_count = bigint(0)

    @gl.public.write
    def submit_paper(
        self,
        title: str,
        abstract: str,
        review_criteria: str,
    ) -> None:
        paper_id = str(int(self.paper_count))
        self.papers[paper_id] = json.dumps({
            "id": paper_id,
            "title": title,
            "abstract": abstract,
            "review_criteria": review_criteria,
            "status": "UNDER_REVIEW",
            "average_score": None,
            "final_decision": None,
        })
        self.paper_review_ids[paper_id] = ""
        self.paper_count = bigint(int(self.paper_count) + 1)

    @gl.public.write
    def submit_review(
        self,
        paper_id: str,
        reviewer_expertise: str,
    ) -> None:
        paper_raw = self.papers.get(paper_id, None)
        if paper_raw is None:
            raise gl.vm.UserError("[EXPECTED] Paper not found")
        paper = json.loads(paper_raw)
        if paper["status"] != "UNDER_REVIEW":
            raise gl.vm.UserError("[EXPECTED] Paper is not under review")

        title = paper["title"]
        abstract = paper["abstract"]
        review_criteria = paper["review_criteria"]

        def review() -> str:
            task = (
                "You are an academic peer reviewer with expertise in: " + reviewer_expertise + "\n\n"
                "PAPER TITLE: " + title + "\n"
                "ABSTRACT: " + abstract + "\n\n"
                "REVIEW CRITERIA: " + review_criteria + "\n\n"
                "Evaluate this paper strictly against the review criteria from your area of expertise.\n"
                "Return ONLY a JSON object:\n"
                "{\"recommendation\": \"ACCEPT\", \"score\": 7, \"strengths\": [], \"weaknesses\": [], \"comments\": \"one sentence\"}\n\n"
                "Rules:\n"
                "- recommendation must be exactly ACCEPT, REJECT, or REVISE\n"
                "- score: integer 1-10, 10 being exceptional\n"
                "- strengths: list of 1-3 points\n"
                "- weaknesses: list of 0-3 points\n"
                "- comments: one sentence summary of your review\n"
                "Return ONLY the JSON, no other text."
            )
            raw = gl.nondet.exec_prompt(task)
            raw = raw.strip()
            if raw.startswith("```"):
                raw = raw.split("```")[1]
                if raw.startswith("json"):
                    raw = raw[4:]
            raw = raw.strip()
            start = raw.find("{")
            end = raw.rfind("}") + 1
            if start >= 0 and end > start:
                raw = raw[start:end]
            parsed = json.loads(raw)
            rec = parsed.get("recommendation", "REVISE")
            if rec not in ("ACCEPT", "REJECT", "REVISE"):
                rec = "REVISE"
            score = parsed.get("score", 5)
            if not isinstance(score, int):
                try:
                    score = int(score)
                except Exception:
                    score = 5
            score = max(1, min(10, score))
            strengths = parsed.get("strengths", [])
            if not isinstance(strengths, list):
                strengths = []
            weaknesses = parsed.get("weaknesses", [])
            if not isinstance(weaknesses, list):
                weaknesses = []
            return json.dumps({
                "recommendation": rec,
                "score": score,
                "strengths": strengths,
                "weaknesses": weaknesses,
                "comments": str(parsed.get("comments", "")),
            })

        result_str = gl.eq_principle.prompt_comparative(
            review,
            principle="The recommendation field must match exactly between validators. score must be within 3 points of each other.",
        )
        result = json.loads(result_str)

        review_id = str(int(self.review_count))
        self.reviews[review_id] = json.dumps({
            "id": review_id,
            "paper_id": paper_id,
            "reviewer_expertise": reviewer_expertise,
            "result": result,
        })
        self.review_count = bigint(int(self.review_count) + 1)

        existing = self.paper_review_ids.get(paper_id, "")
        self.paper_review_ids[paper_id] = (existing + "," + review_id) if existing else review_id

    @gl.public.write
    def finalize_paper(self, paper_id: str) -> None:
        paper_raw = self.papers.get(paper_id, None)
        if paper_raw is None:
            raise gl.vm.UserError("[EXPECTED] Paper not found")
        paper = json.loads(paper_raw)
        if paper["status"] != "UNDER_REVIEW":
            raise gl.vm.UserError("[EXPECTED] Paper already finalized")

        ids_str = self.paper_review_ids.get(paper_id, "")
        review_ids = [r for r in ids_str.split(",") if r]
        if len(review_ids) < MIN_REVIEWS_TO_FINALIZE:
            raise gl.vm.UserError(
                "[EXPECTED] Need at least " + str(MIN_REVIEWS_TO_FINALIZE) + " reviews to finalize"
            )

        recommendations = []
        scores = []
        for rid in review_ids:
            r = json.loads(self.reviews[rid])["result"]
            recommendations.append(r["recommendation"])
            scores.append(r["score"])

        average_score = sum(scores) / len(scores)
        reject_count = recommendations.count("REJECT")
        accept_count = recommendations.count("ACCEPT")

        if reject_count > len(recommendations) / 2:
            decision = "REJECTED"
        elif accept_count > len(recommendations) / 2 and average_score >= 6:
            decision = "ACCEPTED"
        else:
            decision = "REVISE_AND_RESUBMIT"

        paper["status"] = "FINALIZED"
        paper["average_score"] = average_score
        paper["final_decision"] = decision
        self.papers[paper_id] = json.dumps(paper)

    @gl.public.view
    def get_paper(self, paper_id: str) -> str:
        data = self.papers.get(paper_id, None)
        if data is None:
            return json.dumps({"error": "Paper not found"})
        return data

    @gl.public.view
    def get_all_papers(self) -> str:
        all_papers = {}
        for i in range(int(self.paper_count)):
            pid = str(i)
            all_papers[pid] = json.loads(self.papers.get(pid, "{}"))
        return json.dumps(all_papers)

    @gl.public.view
    def get_review(self, review_id: str) -> str:
        data = self.reviews.get(review_id, None)
        if data is None:
            return json.dumps({"error": "Review not found"})
        return data

    @gl.public.view
    def get_paper_reviews(self, paper_id: str) -> str:
        ids_str = self.paper_review_ids.get(paper_id, "")
        review_ids = [r for r in ids_str.split(",") if r]
        result = []
        for rid in review_ids:
            data = self.reviews.get(rid, None)
            if data is not None:
                result.append(json.loads(data))
        return json.dumps(result)

    @gl.public.view
    def get_total_paper_count(self) -> bigint:
        return self.paper_count

    @gl.public.view
    def get_total_review_count(self) -> bigint:
        return self.review_count
