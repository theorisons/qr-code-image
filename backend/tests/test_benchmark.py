"""Tests for the benchmark measurements and for docs/benchmark.md."""

import inspect
import json
import re
from types import SimpleNamespace

import pytest
from PIL import Image

from qrimage import benchmark, config
from qrimage.api import AdvancedOptions
from qrimage.jobs import JobManager
from qrimage.qr import build_qr


def between(text: str, name: str) -> str:
    match = re.search(rf"<!-- {name}:start -->\n(.*?)\n<!-- {name}:end -->", text, re.DOTALL)
    assert match is not None, f"Markers for {name} are missing"
    return match.group(1)


def real_images() -> list[dict]:
    return benchmark.load_results()["error_correction"]["images"]


def measured(level, prompt, seed, score=50, seconds=10.0, power="AC Power"):
    spec = build_qr(benchmark.CONTENT, ec=level)
    return {
        "level": level,
        "prompt": prompt,
        "seed": seed,
        "version": spec.version,
        "canvas": spec.canvas,
        "seconds": seconds,
        "score": score,
        "successful_reads": round(score * 24 / 100),
        "total_reads": 24,
        "power": power,
    }


def full_section(h_score=60, m_score=40, power="AC Power"):
    images = []
    for prompt, seed in benchmark.PAIRS:
        images.append(measured("H", prompt, seed, score=h_score, seconds=90.0, power=power))
        images.append(measured("M", prompt, seed, score=m_score, seconds=70.0, power=power))
    return {
        "content": benchmark.CONTENT,
        "parameters": {"steps": 30, "guidance_scale": 7.5, "controlnet_scale": 1.3},
        "images": images,
    }


class Recorder:
    """Stands in for the GPU: it records its calls, and can fail on one of them."""

    def __init__(self, fail_at=None):
        self.calls = []
        self.loads = 0
        self.fail_at = fail_at

    def load(self):
        self.loads += 1
        return "pipeline"

    def generate(self, pipeline, spec, prompt, seed):
        assert pipeline == "pipeline"
        if len(self.calls) == self.fail_at:
            raise RuntimeError("interrupted")
        self.calls.append((spec.ec, prompt, seed))
        return Image.new("RGB", (spec.canvas, spec.canvas), (10, 20, 30))

    def score(self, image, expected):
        assert expected == benchmark.CONTENT
        return SimpleNamespace(score=75, successful_reads=18, total_reads=24)

    def run(self, limit=4):
        return benchmark.measure_error_correction(
            limit,
            pipeline_loader=self.load,
            generator=self.generate,
            scorer=self.score,
            power_source=lambda: "Battery Power",
        )


@pytest.fixture
def files(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "RESULTS_FILE", tmp_path / "benchmark.json")
    monkeypatch.setattr(benchmark, "DOC_FILE", tmp_path / "benchmark.md")
    monkeypatch.setattr(benchmark, "README_FILE", tmp_path / "README.md")
    monkeypatch.setattr(benchmark, "IMAGES_DIR", tmp_path / "images")
    return tmp_path


# The plan


def test_plan_has_at_least_ten_images_per_level():
    plan = benchmark.error_correction_plan()
    for level in ("H", "M"):
        assert len([image for image in plan if image["level"] == level]) >= 10


def test_both_levels_use_the_same_prompts_and_seeds():
    plan = benchmark.error_correction_plan()
    pairs = {level: [(i["prompt"], i["seed"]) for i in plan if i["level"] == level] for level in ("H", "M")}
    assert pairs["H"] == pairs["M"]
    assert len(set(pairs["H"])) == len(pairs["H"])


# Batches


def test_a_batch_stops_at_its_limit_and_says_what_is_left(files):
    recorder = Recorder()
    total = len(benchmark.error_correction_plan())

    assert recorder.run(limit=3) == total - 3

    assert len(recorder.calls) == 3
    assert len(benchmark.load_results()["error_correction"]["images"]) == 3


@pytest.mark.parametrize("limit", [0, 5, -1])
def test_a_batch_of_a_refused_size_does_nothing(files, limit):
    recorder = Recorder()

    with pytest.raises(ValueError):
        recorder.run(limit=limit)

    assert recorder.loads == 0
    assert not benchmark.RESULTS_FILE.exists()


def test_batches_add_up_and_never_redo_an_image(files):
    recorder = Recorder()
    total = len(benchmark.error_correction_plan())

    while recorder.run() > 0:
        pass

    assert len(recorder.calls) == total
    assert len(set(recorder.calls)) == total
    assert not benchmark.pending_images(benchmark.load_results()["error_correction"]["images"])


def test_nothing_left_does_not_load_the_models(files):
    recorder = Recorder()
    while recorder.run() > 0:
        pass
    loads = recorder.loads

    assert recorder.run() == 0
    assert recorder.loads == loads


def test_an_interrupted_batch_keeps_what_it_finished_and_continues(files):
    interrupted = Recorder(fail_at=2)
    with pytest.raises(RuntimeError):
        interrupted.run()

    assert len(benchmark.load_results()["error_correction"]["images"]) == 2
    following = Recorder()
    following.run()
    assert following.calls[0] not in interrupted.calls
    assert len(following.calls) == 4
    assert len(benchmark.load_results()["error_correction"]["images"]) == 6


def test_each_image_records_what_the_document_needs(files):
    Recorder().run(limit=1)

    section = benchmark.load_results()["error_correction"]
    image = section["images"][0]
    spec = build_qr(benchmark.CONTENT, ec=image["level"])
    assert section["content"] == benchmark.CONTENT
    assert section["parameters"]["steps"] == config.STEPS
    assert image["version"] == spec.version
    assert image["canvas"] == spec.canvas
    assert image["score"] == 75
    assert (image["successful_reads"], image["total_reads"]) == (18, 24)
    assert image["power"] == "Battery Power"
    assert image["seconds"] >= 0
    saved = benchmark.IMAGES_DIR / "error-correction" / image["level"] / f"{image['seed']}.png"
    assert saved.is_file()


def test_the_results_file_is_valid_json_after_each_batch(files):
    Recorder().run(limit=2)
    assert isinstance(json.loads(benchmark.RESULTS_FILE.read_text()), dict)
    assert not list(files.glob("*.tmp"))


# Power


@pytest.mark.parametrize("source", ["AC Power", "Battery Power"])
def test_power_source_is_read_from_pmset(source):
    output = f"Now drawing from '{source}'\n -InternalBattery-0 (id=1)\t69%; discharging; present: true\n"
    assert benchmark.parse_power_source(output) == source


def test_power_source_missing_is_an_error():
    with pytest.raises(ValueError):
        benchmark.parse_power_source("nothing useful")


# Conclusion and report


def test_the_higher_mean_score_wins():
    assert benchmark.best_level(full_section(h_score=60, m_score=40)["images"]) == "H"
    assert benchmark.best_level(full_section(h_score=40, m_score=60)["images"]) == "M"


def test_h_stays_on_a_tie():
    assert benchmark.best_level(full_section(h_score=50, m_score=50)["images"]) == "H"


def test_report_gives_each_level_its_numbers():
    text = benchmark.render_error_correction(full_section())
    h, m = (build_qr(benchmark.CONTENT, ec=level) for level in ("H", "M"))
    images = len(benchmark.PAIRS)
    assert f"| H | {images} | {h.version} | {h.canvas} | 60.0 | 60 | 60 | 60 | {images} of {images} | 90.0 |" in text
    assert f"| M | {images} | {m.version} | {m.canvas} | 40.0 | 40 | 40 | 40 | 0 of {images} | 70.0 |" in text


def test_report_has_one_row_per_prompt_and_seed():
    text = benchmark.render_error_correction(full_section())
    prompt, seed = benchmark.PAIRS[3]
    assert f"| {prompt} | {seed} | 60 | 40 | 90.0 | 70.0 |" in text


def test_report_states_the_power_source():
    text = benchmark.render_error_correction(full_section(power="Battery Power"))
    assert f"Battery Power for {2 * len(benchmark.PAIRS)} images" in text


@pytest.mark.parametrize(("h_score", "m_score", "level"), [(60, 40, "H"), (40, 60, "M")])
def test_report_names_the_chosen_level(h_score, m_score, level):
    text = benchmark.render_error_correction(full_section(h_score, m_score))
    assert f"`config.ERROR_CORRECTION` is `{level}`" in text


def test_report_refuses_incomplete_data():
    section = full_section()
    section["images"].pop()
    with pytest.raises(ValueError):
        benchmark.render_error_correction(section)


def test_writing_the_report_keeps_the_rest_of_the_document(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section()}))
    benchmark.DOC_FILE.write_text("# Benchmark\n\nHand-written.\n\n<!-- error-correction:start -->\nold\n<!-- error-correction:end -->\n\nAfter.\n")

    benchmark.write_report()

    text = benchmark.DOC_FILE.read_text()
    assert "Hand-written." in text
    assert "After." in text
    assert "old" not in text
    assert "Conclusion" in text


def test_writing_the_report_creates_the_document(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section()}))

    benchmark.write_report()

    text = benchmark.DOC_FILE.read_text()
    assert text.startswith("# Benchmark")
    assert "computer score" in text
    assert "this one Mac" in text


def test_writing_the_report_twice_changes_nothing(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section()}))

    benchmark.write_report()
    first = benchmark.DOC_FILE.read_text()
    benchmark.write_report()

    assert benchmark.DOC_FILE.read_text() == first


def test_replacing_a_section_keeps_dollar_signs_and_backslashes():
    document = "<!-- a:start -->\nold\n<!-- a:end -->\n"
    assert "c:\\1 $x" in benchmark.replace_section(document, "a", "c:\\1 $x")


# The default is used everywhere


def test_every_default_is_the_one_in_the_config():
    assert build_qr(benchmark.CONTENT).ec == config.ERROR_CORRECTION
    assert AdvancedOptions().ec == config.ERROR_CORRECTION
    assert inspect.signature(JobManager.submit).parameters["ec"].default == config.ERROR_CORRECTION


# The real measurements


def test_real_measurements_are_complete():
    images = real_images()
    assert not benchmark.pending_images(images)
    for level in ("H", "M"):
        assert len([image for image in images if image["level"] == level]) >= 10
    assert all(image["seconds"] > 0 and image["total_reads"] > 0 for image in images)


def test_real_measurements_use_the_same_prompts_and_seeds():
    pairs = {
        level: sorted((image["prompt"], image["seed"]) for image in real_images() if image["level"] == level)
        for level in ("H", "M")
    }
    assert pairs["H"] == pairs["M"]


def test_real_measurements_were_on_the_default_settings():
    parameters = benchmark.load_results()["error_correction"]["parameters"]
    assert parameters["steps"] == config.STEPS
    assert parameters["guidance_scale"] == config.GUIDANCE_SCALE
    assert parameters["controlnet_scale"] == config.CONTROLNET_SCALE
    assert parameters["negative_prompt"] == config.NEGATIVE_PROMPT


def test_real_scores_follow_the_score_formula():
    for image in real_images():
        assert image["score"] == round(100 * image["successful_reads"] / image["total_reads"])


def test_the_doc_is_what_the_raw_data_gives():
    text = benchmark.DOC_FILE.read_text()
    expected = "## Error correction: H against M\n\n" + benchmark.render_error_correction(
        benchmark.load_results()["error_correction"]
    )
    assert between(text, "error-correction") == expected.strip()


def test_the_default_matches_the_conclusion():
    assert config.ERROR_CORRECTION == benchmark.best_level(real_images())
    assert f"`config.ERROR_CORRECTION` is `{config.ERROR_CORRECTION}`" in benchmark.DOC_FILE.read_text()


def test_the_doc_records_the_power_source_of_every_image():
    power = sorted({image["power"] for image in real_images()})
    assert power
    section = between(benchmark.DOC_FILE.read_text(), "error-correction")
    for source in power:
        assert source in section


def test_the_doc_says_these_are_computer_scores_on_this_mac():
    text = benchmark.DOC_FILE.read_text()
    assert "computer score" in text
    assert "this one Mac" in text


# The numbers of the video


def real_video() -> dict:
    return benchmark.load_results()["video"]


def video_image(prompt, seed, score=30, improved=None, seconds=60.0, power="AC Power"):
    image = {
        "prompt": prompt,
        "seed": seed,
        "version": 3,
        "canvas": 736,
        "seconds": seconds,
        "score": score,
        "successful_reads": round(score * 24 / 100),
        "total_reads": 24,
        "power": power,
    }
    if improved is not None:
        image["improvement"] = {
            "seconds": 10.0,
            "score": improved,
            "successful_reads": round(improved * 24 / 100),
            "total_reads": 24,
            "power": power,
        }
    return image


def video_section(power="AC Power"):
    """Ten images at 60, twenty 20 -> 55, ten 40 -> 30, ten 0 -> 0, spread over every prompt."""
    outcomes = [(60, None)] * 10 + [(20, 55)] * 20 + [(40, 30)] * 10 + [(0, 0)] * 10
    return {
        "content": benchmark.CONTENT,
        "level": "H",
        "parameters": {"steps": 30, "guidance_scale": 7.5, "controlnet_scale": 1.3},
        "images": [
            video_image(prompt, seed, score, improved, power=power)
            for (prompt, seed), (score, improved) in zip(benchmark.VIDEO_PAIRS, outcomes)
        ],
    }


class VideoRecorder:
    """Stands in for the GPU. `scores` maps a seed to its score, 30 otherwise."""

    def __init__(self, scores=None, improved_score=40, fail_at=None):
        self.scores = scores or {}
        self.improved_score = improved_score
        self.fail_at = fail_at
        self.loads = 0
        self.generated = []
        self.improved = []

    def load(self):
        self.loads += 1
        return "pipeline"

    def generate(self, pipeline, spec, prompt, seed):
        assert pipeline == "pipeline"
        assert spec.ec == config.ERROR_CORRECTION
        if len(self.generated) == self.fail_at:
            raise RuntimeError("interrupted")
        self.generated.append((prompt, seed))
        image = Image.new("RGB", (spec.canvas, spec.canvas), (10, 20, 30))
        image.info["score"] = self.scores.get(seed, 30)
        return image

    def improve(self, pipeline, spec, image):
        assert pipeline == "pipeline"
        assert image.size == (spec.canvas, spec.canvas)
        if len(self.improved) == self.fail_at:
            raise RuntimeError("interrupted")
        self.improved.append(image.getpixel((0, 0)))
        result = Image.new("RGB", image.size, (200, 210, 220))
        result.info["score"] = self.improved_score
        return result

    def score(self, image, expected):
        assert expected == benchmark.CONTENT
        score = image.info["score"]
        return SimpleNamespace(score=score, successful_reads=round(score * 24 / 100), total_reads=24)

    def run(self, limit=4):
        return benchmark.measure_video(
            limit,
            pipeline_loader=self.load,
            generator=self.generate,
            scorer=self.score,
            power_source=lambda: "AC Power",
        )

    def run_improvement(self, limit=4):
        return benchmark.improve_video(
            limit,
            pipeline_loader=self.load,
            improver=self.improve,
            scorer=self.score,
            power_source=lambda: "Battery Power",
        )

    def generate_all(self):
        while self.run() > 0:
            pass


def test_the_video_plan_is_fifty_images_over_five_prompts():
    plan = benchmark.video_plan()
    assert len(plan) == 50
    assert len({(image["prompt"], image["seed"]) for image in plan}) == 50
    prompts = {image["prompt"] for image in plan}
    assert len(prompts) == 5
    assert all(len([image for image in plan if image["prompt"] == prompt]) == 10 for prompt in prompts)


def test_the_video_seeds_are_all_different():
    seeds = [image["seed"] for image in benchmark.video_plan()]
    assert len(set(seeds)) == 50


def test_the_video_images_do_not_reuse_those_of_the_error_correction_comparison():
    earlier = {(prompt, seed) for prompt, seed in benchmark.PAIRS}
    assert not earlier & set(benchmark.VIDEO_PAIRS)


def test_a_video_batch_stops_at_its_limit_and_says_what_is_left(files):
    recorder = VideoRecorder()

    assert recorder.run(limit=3) == 47

    assert len(recorder.generated) == 3
    assert len(benchmark.load_results()["video"]["images"]) == 3


@pytest.mark.parametrize("limit", [0, 5, -1])
def test_a_video_batch_of_a_refused_size_does_nothing(files, limit):
    recorder = VideoRecorder()

    with pytest.raises(ValueError):
        recorder.run(limit=limit)
    with pytest.raises(ValueError):
        recorder.run_improvement(limit=limit)

    assert recorder.loads == 0
    assert not benchmark.RESULTS_FILE.exists()


def test_video_batches_add_up_and_never_redo_an_image(files):
    recorder = VideoRecorder()

    recorder.generate_all()

    assert len(recorder.generated) == 50
    assert len(set(recorder.generated)) == 50


def test_an_interrupted_video_batch_keeps_what_it_finished_and_continues(files):
    interrupted = VideoRecorder(fail_at=2)
    with pytest.raises(RuntimeError):
        interrupted.run()

    assert len(benchmark.load_results()["video"]["images"]) == 2
    following = VideoRecorder()
    following.run()
    assert not set(following.generated) & set(interrupted.generated)
    assert len(benchmark.load_results()["video"]["images"]) == 6


def test_a_finished_video_does_not_load_the_models(files):
    recorder = VideoRecorder()
    recorder.generate_all()
    loads = recorder.loads

    assert recorder.run() == 0
    assert recorder.loads == loads


def test_measuring_the_video_keeps_the_error_correction_data(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section()}))

    VideoRecorder().run(limit=1)

    assert benchmark.load_results()["error_correction"] == full_section()


def test_each_video_image_records_what_the_document_needs(files):
    VideoRecorder(scores={111: 75}).run(limit=1)

    section = benchmark.load_results()["video"]
    image = section["images"][0]
    spec = build_qr(benchmark.CONTENT)
    assert section["content"] == benchmark.CONTENT
    assert section["level"] == config.ERROR_CORRECTION
    assert section["parameters"]["steps"] == config.STEPS
    assert section["parameters"]["controlnet_scale"] == config.CONTROLNET_SCALE
    assert image["seed"] == 111
    assert (image["version"], image["canvas"]) == (spec.version, spec.canvas)
    assert (image["score"], image["successful_reads"], image["total_reads"]) == (75, 18, 24)
    assert image["power"] == "AC Power"
    assert image["seconds"] >= 0
    assert (benchmark.IMAGES_DIR / "video" / "111.png").is_file()


def test_improvement_waits_for_every_image_to_be_generated(files):
    recorder = VideoRecorder()
    recorder.run(limit=2)
    loads = recorder.loads

    with pytest.raises(ValueError):
        recorder.run_improvement()

    assert recorder.loads == loads
    assert recorder.improved == []


def test_improvement_with_no_data_is_refused(files):
    with pytest.raises(ValueError):
        VideoRecorder().run_improvement()


def test_only_images_below_fifty_are_improved(files):
    scores = {seed: 50 for _, seed in benchmark.VIDEO_PAIRS}
    scores[111] = 49
    scores[212] = 0
    recorder = VideoRecorder(scores=scores)
    recorder.generate_all()

    assert recorder.run_improvement() == 0

    images = benchmark.load_results()["video"]["images"]
    assert {image["seed"] for image in images if "improvement" in image} == {111, 212}
    assert len(recorder.improved) == 2


def test_improvement_records_its_result_beside_the_original(files):
    recorder = VideoRecorder(scores={111: 20}, improved_score=75)
    recorder.generate_all()
    original = (benchmark.IMAGES_DIR / "video" / "111.png").read_bytes()

    recorder.run_improvement(limit=1)

    section = benchmark.load_results()["video"]
    image = next(item for item in section["images"] if item["seed"] == 111)
    assert image["score"] == 20
    improvement = image["improvement"]
    assert (improvement["score"], improvement["successful_reads"], improvement["total_reads"]) == (75, 18, 24)
    assert improvement["power"] == "Battery Power"
    assert improvement["seconds"] >= 0
    assert section["improvement_parameters"]["iterations"] == config.SRMPGD_ITERATIONS
    assert (benchmark.IMAGES_DIR / "video" / "111.png").read_bytes() == original
    assert (benchmark.IMAGES_DIR / "video" / "111-improved.png").is_file()


def test_improvement_starts_from_the_saved_image(files):
    recorder = VideoRecorder(scores={111: 20})
    recorder.generate_all()

    recorder.run_improvement(limit=1)

    assert recorder.improved == [(10, 20, 30)]


def test_improvement_batches_add_up_and_never_redo_an_image(files):
    recorder = VideoRecorder()
    recorder.generate_all()

    assert recorder.run_improvement(limit=3) == 47
    while recorder.run_improvement() > 0:
        pass

    assert len(recorder.improved) == 50
    assert not benchmark.pending_improvements(benchmark.load_results()["video"]["images"])


def test_an_interrupted_improvement_keeps_what_it_finished(files):
    recorder = VideoRecorder()
    recorder.generate_all()

    interrupted = VideoRecorder(fail_at=1)
    with pytest.raises(RuntimeError):
        interrupted.run_improvement()

    images = benchmark.load_results()["video"]["images"]
    assert len([image for image in images if "improvement" in image]) == 1
    assert len(benchmark.pending_improvements(images)) == 49


def test_a_finished_improvement_does_not_load_the_models(files):
    recorder = VideoRecorder(scores={seed: 80 for _, seed in benchmark.VIDEO_PAIRS})
    recorder.generate_all()
    loads = recorder.loads

    assert recorder.run_improvement() == 0
    assert recorder.loads == loads


def test_the_score_after_improvement_is_not_the_best_of_both():
    prompt, seed = benchmark.VIDEO_PAIRS[0]
    assert benchmark.score_after_improvement(video_image(prompt, seed, 40, improved=30)) == 30
    assert benchmark.score_after_improvement(video_image(prompt, seed, 40, improved=70)) == 70
    assert benchmark.score_after_improvement(video_image(prompt, seed, 60)) == 60


def test_video_report_gives_both_stages():
    text = benchmark.render_video(video_section())
    assert "| As generated | 28.0 | 20 | 0 | 60 | 10 of 50 (20%) |" in text
    assert "| After SR-MPGD on the images below 50 | 40.0 | 55 | 0 | 60 | 30 of 50 (60%) |" in text


def test_video_report_gives_the_seconds_per_image():
    text = benchmark.render_video(video_section())
    assert "| Generation | 50 | 60.0 | 60 | 60 |" in text
    assert "| SR-MPGD | 40 | 10.0 | 10 | 10 |" in text
    assert "68.0 s per image" in text


def test_video_report_gives_the_score_distribution():
    text = benchmark.render_video(video_section())
    for row in ("| 0 | 10 | 10 |", "| 1 to 24 | 20 | 0 |", "| 25 to 49 | 10 | 10 |", "| 50 to 74 | 10 | 30 |"):
        assert row in text
    assert "| 75 to 99 | 0 | 0 |" in text
    assert "| 100 | 0 | 0 |" in text


def test_every_score_falls_in_exactly_one_band():
    for score in range(101):
        assert sum(low <= score <= high for low, high in benchmark.SCORE_BANDS) == 1


def test_video_report_counts_scores_that_rose_and_fell():
    text = benchmark.render_video(video_section())
    assert "Of the 40 images improved, the score rose on 20, fell on 10 and stayed the same on 10." in text


def test_video_report_gives_each_prompt_its_numbers():
    text = benchmark.render_video(video_section())
    for prompt, _ in benchmark.SUBJECTS:
        assert f"| {prompt} | 10 | 28.0 | 2 of 10 (20%) | 40.0 | 6 of 10 (60%) |" in text


def test_video_report_states_the_power_source():
    text = benchmark.render_video(video_section(power="Battery Power"))
    assert "generation: Battery Power for 50 images; SR-MPGD: Battery Power for 40 images" in text


def test_video_report_says_these_are_computer_scores_on_this_mac():
    text = benchmark.render_video(video_section())
    assert "computer scores" in text
    assert "this one Mac" in text


def test_video_report_with_no_image_below_fifty():
    section = video_section()
    section["images"] = [video_image(prompt, seed, 70) for prompt, seed in benchmark.VIDEO_PAIRS]

    text = benchmark.render_video(section)

    assert "| As generated | 70.0 | 70 | 70 | 70 | 50 of 50 (100%) |" in text
    assert "| SR-MPGD |" not in text


def test_video_report_refuses_missing_images():
    section = video_section()
    section["images"].pop()
    with pytest.raises(ValueError):
        benchmark.render_video(section)
    with pytest.raises(ValueError):
        benchmark.render_video_summary(section)


def test_video_report_refuses_missing_improvements():
    section = video_section()
    del section["images"][12]["improvement"]
    with pytest.raises(ValueError):
        benchmark.render_video(section)
    with pytest.raises(ValueError):
        benchmark.render_video_summary(section)


def test_readme_summary_gives_the_numbers():
    text = benchmark.render_video_summary(video_section())
    assert "60.0 seconds per image" in text
    assert "10 of 50 (20%) images score 50 or more" in text
    assert "The mean score is 28.0." in text
    assert "on the 40 images below 50" in text
    assert "30 of 50 (60%) images score 50 or more" in text
    assert "The mean score is 40.0." in text
    assert "computer scores" in text
    assert "this one Mac" in text
    assert "docs/benchmark.md" in text
    assert "docs/feasibility.md" in text


README_WITH_MARKERS = "# Title\n\n<!-- measured-results:start -->\nold\n<!-- measured-results:end -->\n\n## Limits\n"


def test_writing_the_report_fills_the_doc_and_the_readme(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section(), "video": video_section()}))
    benchmark.README_FILE.write_text(README_WITH_MARKERS)

    benchmark.write_report()

    document = benchmark.DOC_FILE.read_text()
    assert between(document, "video").startswith("## Video numbers")
    assert between(document, "error-correction").startswith("## Error correction")
    readme = benchmark.README_FILE.read_text()
    assert between(readme, "measured-results") == benchmark.render_video_summary(video_section())
    assert readme.startswith("# Title")
    assert readme.endswith("## Limits\n")
    assert "old" not in readme


def test_writing_the_report_without_the_video_leaves_the_readme_alone(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section()}))
    benchmark.README_FILE.write_text(README_WITH_MARKERS)

    benchmark.write_report()

    assert benchmark.README_FILE.read_text() == README_WITH_MARKERS
    assert "video:start" not in benchmark.DOC_FILE.read_text()


def test_writing_the_report_twice_with_the_video_changes_nothing(files):
    benchmark.RESULTS_FILE.write_text(json.dumps({"error_correction": full_section(), "video": video_section()}))
    benchmark.README_FILE.write_text(README_WITH_MARKERS)

    benchmark.write_report()
    document, readme = benchmark.DOC_FILE.read_text(), benchmark.README_FILE.read_text()
    benchmark.write_report()

    assert benchmark.DOC_FILE.read_text() == document
    assert benchmark.README_FILE.read_text() == readme


@pytest.mark.parametrize(
    ("command", "function"), [("video", "measure_video"), ("video-improve", "improve_video")]
)
def test_the_commands_run_their_measurement(monkeypatch, capsys, command, function):
    calls = []
    monkeypatch.setattr(benchmark, function, lambda limit: calls.append(limit) or 7)

    assert benchmark.main([command, "--limit", "2"]) == 0

    assert calls == [2]
    assert f"{command}: 7 images left" in capsys.readouterr().out


# The real numbers of the video


def real_scores_of(image):
    yield image
    if "improvement" in image:
        yield image["improvement"]


def test_real_video_has_every_image():
    images = real_video()["images"]
    assert not benchmark.pending_video_images(images)
    assert len(images) == 50
    assert len({image["prompt"] for image in images}) == 5


def test_real_video_is_on_the_default_settings():
    section = real_video()
    parameters = section["parameters"]
    assert parameters["steps"] == config.STEPS
    assert parameters["guidance_scale"] == config.GUIDANCE_SCALE
    assert parameters["controlnet_scale"] == config.CONTROLNET_SCALE
    assert parameters["negative_prompt"] == config.NEGATIVE_PROMPT
    assert section["level"] == config.ERROR_CORRECTION
    assert section["improvement_parameters"]["iterations"] == config.SRMPGD_ITERATIONS
    assert section["improvement_parameters"]["learning_rate"] == config.SRMPGD_LEARNING_RATE
    assert section["improvement_parameters"]["scanning_weight"] == config.SRMPGD_SCANNING_WEIGHT


def test_real_video_improved_exactly_the_images_below_fifty():
    for image in real_video()["images"]:
        assert ("improvement" in image) == (image["score"] < 50)


def test_real_video_scores_follow_the_score_formula():
    for image in real_video()["images"]:
        for measured in real_scores_of(image):
            assert measured["total_reads"] == 24
            assert measured["score"] == round(100 * measured["successful_reads"] / measured["total_reads"])


def test_real_video_records_time_and_power():
    for image in real_video()["images"]:
        for measured in real_scores_of(image):
            assert measured["seconds"] > 0
            assert measured["power"] in ("AC Power", "Battery Power")


def test_the_doc_has_the_video_numbers_of_the_raw_data():
    expected = "## Video numbers\n\n" + benchmark.render_video(real_video())
    assert between(benchmark.DOC_FILE.read_text(), "video") == expected.strip()


def test_the_readme_has_the_video_numbers_of_the_raw_data():
    readme = benchmark.README_FILE.read_text()
    assert between(readme, "measured-results") == benchmark.render_video_summary(real_video()).strip()


def test_the_video_section_says_these_are_computer_scores_on_this_mac():
    section = between(benchmark.DOC_FILE.read_text(), "video")
    assert "computer scores" in section
    assert "this one Mac" in section
