from __future__ import annotations

import base64
import json
import math
import os
import shutil
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError

from robot_data_studio.formats.models import DatasetAdapter

from .cost import extract_token_usage, normalize_provider_response, normalize_token_usage
from .field_rules import FieldRuleProfile, SignalRule
from .models import VlmEvaluation, VlmSettings


class VlmEvaluationError(RuntimeError):
    pass


@dataclass(frozen=True)
class SampledVideoFrame:
    image: bytes
    timestamp: float | None = None
    label: str = ""


def _import_imageio_ffmpeg():
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]
    except ImportError:
        return None
    return imageio_ffmpeg


class VlmTaskSuccessEvaluator:
    def evaluate(
        self,
        reader: DatasetAdapter,
        episode_index: int,
        settings: VlmSettings,
        *,
        field_rules: FieldRuleProfile | None = None,
    ) -> VlmEvaluation:
        episode = reader.episode(episode_index)
        task = episode.tasks[0] if episode.tasks else "No task description provided."
        video_path = self._select_video_path(reader.root, episode.video_files)
        if video_path is None:
            raise VlmEvaluationError("VLM task success requires at least one local video file.")
        supplemental_video_paths = self._supplemental_video_paths(reader.root, episode.video_files, video_path)
        if settings.provider == "Gemini":
            return self._evaluate_gemini(video_path, task, settings)
        if settings.provider == "Local":
            return self._evaluate_local(video_path, task)
        return self._evaluate_openai_compatible(
            video_path,
            task,
            episode.duration_seconds,
            settings,
            trajectory_frames=reader.read_episode_frames(episode_index),
            supplemental_video_paths=supplemental_video_paths,
            field_rules=field_rules,
        )

    def _evaluate_local(self, video_path: Path, task: str) -> VlmEvaluation:
        return VlmEvaluation(
            success=True,
            score=0.5,
            reason=(
                "Local VLM provider is selected but no local vision model adapter is configured. "
                f"Video exists at {video_path.name}; task was not semantically judged: {task}"
            ),
        )

    def _evaluate_gemini(self, video_path: Path, task: str, settings: VlmSettings) -> VlmEvaluation:
        api_key = settings.api_key or os.environ.get("GOOGLE_API_KEY")
        if not api_key:
            raise VlmEvaluationError("Set GOOGLE_API_KEY or enter an API key to use Gemini VLM scoring.")
        try:
            import google.generativeai as genai  # type: ignore[import-not-found]
        except ImportError as error:
            raise VlmEvaluationError("Install google-generativeai to use Gemini VLM scoring.") from error
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(settings.model)
        prompt = self._prompt(settings, task)
        response = model.generate_content(
            [
                {"mime_type": "video/mp4", "data": video_path.read_bytes()},
                prompt,
            ],
            generation_config={
                "response_mime_type": "application/json",
                "temperature": 0.0,
            },
        )
        raw_response = normalize_provider_response(response)
        return self._parse_evaluation(
            str(raw_response.get("text") or ""),
            raw_response=raw_response,
            token_usage=extract_token_usage(raw_response),
            # Gemini receives one video media item in this request.
            image_count=1,
        )

    def _evaluate_openai_compatible(
        self,
        video_path: Path,
        task: str,
        duration_seconds: float,
        settings: VlmSettings,
        trajectory_frames: list[Any] | None = None,
        supplemental_video_paths: list[tuple[str, Path]] | None = None,
        field_rules: FieldRuleProfile | None = None,
    ) -> VlmEvaluation:
        api_key = settings.api_key or os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise VlmEvaluationError("Set OPENAI_API_KEY or enter an API key to use OpenAI VLM scoring.")
        sample_times = self._keyframe_times(
            trajectory_frames or [],
            settings.sample_frames,
            field_rules=field_rules,
        )
        sampled_frames = self._sample_video_frames(
            video_path,
            duration_seconds,
            settings.sample_frames,
            sample_times=sample_times,
        )
        if not sampled_frames:
            raise VlmEvaluationError("Could not sample frames for OpenAI-compatible VLM scoring.")
        if supplemental_video_paths:
            supplemental_time = sample_times[-1] if sample_times else max(duration_seconds, 0.0)
            for label, path in supplemental_video_paths:
                supplemental_frames = self._sample_video_frames(
                    path,
                    duration_seconds,
                    1,
                    sample_times=[supplemental_time],
                )
                for frame in supplemental_frames:
                    sampled_frames.append(
                        SampledVideoFrame(
                            image=frame.image,
                            timestamp=frame.timestamp,
                            label=f"supplemental final frame from {label}",
                        )
                    )
        content: list[dict[str, Any]] = [{"type": "text", "text": self._prompt(settings, task)}]
        for index, frame in enumerate(sampled_frames, start=1):
            if isinstance(frame, SampledVideoFrame):
                image_bytes = frame.image
                label = frame.label or f"frame {index}"
                if frame.timestamp is not None:
                    label = f"{label} at {frame.timestamp:.2f}s"
                content.append({"type": "text", "text": label})
            else:
                image_bytes = frame
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{base64.b64encode(image_bytes).decode('ascii')}",
                        "detail": "high",
                    },
                }
            )
        actual_image_count = sum(
            1 for item in content if isinstance(item, Mapping) and item.get("type") == "image_url"
        )
        payload = {
            "model": settings.model,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a strict robot demonstration evaluator. "
                        "Return only JSON with keys success, score, and reason."
                    ),
                },
                {"role": "user", "content": content},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        base_url = settings.api_base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        endpoint = f"{base_url.rstrip('/')}/chat/completions"
        body = json.dumps(payload).encode("utf-8")
        request = urlrequest.Request(
            endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "api-key": api_key,
                "Content-Type": "application/json",
            },
        )
        try:
            with urlrequest.urlopen(request, timeout=60) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            detail = error.read().decode("utf-8", errors="replace")
            raise VlmEvaluationError(f"OpenAI-compatible VLM request failed: {detail}") from error
        except (OSError, URLError, json.JSONDecodeError) as error:
            raise VlmEvaluationError(f"OpenAI-compatible VLM request failed: {error}") from error
        content_text = self._response_content_text(result)
        return self._parse_evaluation(
            content_text,
            raw_response=result,
            token_usage=extract_token_usage(result),
            image_count=actual_image_count,
        )

    def _sample_video_frames(
        self,
        video_path: Path,
        duration_seconds: float,
        sample_frames: int,
        sample_times: list[float] | None = None,
    ) -> list[SampledVideoFrame]:
        ffmpeg = self._ffmpeg_path()
        if not ffmpeg:
            raise VlmEvaluationError("ffmpeg is required to sample frames for OpenAI-compatible VLM scoring.")
        with tempfile.TemporaryDirectory() as directory:
            if sample_times:
                sampled = []
                labels = self._keyframe_labels(len(sample_times))
                for index, timestamp in enumerate(sample_times):
                    output = Path(directory) / f"frame-{index:03d}.jpg"
                    command = [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-ss",
                        f"{timestamp:.3f}",
                        "-i",
                        str(video_path),
                        "-frames:v",
                        "1",
                        str(output),
                    ]
                    subprocess.run(command, check=True)
                    if output.is_file():
                        sampled.append(
                            SampledVideoFrame(
                                image=output.read_bytes(),
                                timestamp=timestamp,
                                label=labels[index],
                            )
                        )
                return sampled

            output_pattern = Path(directory) / "frame-%03d.jpg"
            fps = max(sample_frames / max(duration_seconds, 1.0), 0.1)
            command = [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(video_path),
                "-vf",
                f"fps={fps}",
                "-frames:v",
                str(sample_frames),
                str(output_pattern),
            ]
            subprocess.run(command, check=True)
            frames = sorted(Path(directory).glob("frame-*.jpg"))
            return [SampledVideoFrame(image=frame.read_bytes()) for frame in frames]

    def _select_video_path(self, root: Path, video_files: dict[str, str]) -> Path | None:
        candidates = [(key, root / path) for key, path in video_files.items()]
        existing = [(key, path) for key, path in candidates if path.is_file()]
        if not existing:
            return None

        def priority(item: tuple[str, Path]) -> tuple[int, str]:
            key = item[0].lower()
            if "cam_high" in key or "high" in key:
                return (0, key)
            if "main" in key or "front" in key or "overhead" in key:
                return (1, key)
            if "wrist" not in key:
                return (2, key)
            return (3, key)

        return min(existing, key=priority)[1]

    def _supplemental_video_paths(
        self,
        root: Path,
        video_files: dict[str, str],
        primary_path: Path,
    ) -> list[tuple[str, Path]]:
        candidates = [
            (key, root / path)
            for key, path in video_files.items()
            if root / path != primary_path and (root / path).is_file()
        ]

        def priority(item: tuple[str, Path]) -> tuple[int, str]:
            key = item[0].lower()
            if "cam_low" in key or "low" in key:
                return (0, key)
            if "wrist" not in key:
                return (1, key)
            return (2, key)

        return sorted(candidates, key=priority)

    def _keyframe_times(
        self,
        trajectory_frames: list[Any],
        sample_frames: int,
        *,
        field_rules: FieldRuleProfile | None = None,
    ) -> list[float]:
        if not trajectory_frames or sample_frames <= 0:
            return []
        timestamps = [float(frame.timestamp) for frame in trajectory_frames]
        final_time = timestamps[-1]
        if sample_frames == 1:
            return [final_time]

        gripper_times = self._last_gripper_event_times(trajectory_frames, field_rules)
        anchors = [timestamps[0], *gripper_times, final_time]
        deduped = []
        for timestamp in anchors:
            if not any(abs(timestamp - existing) < 0.05 for existing in deduped):
                deduped.append(timestamp)
        if len(deduped) > sample_frames:
            keep_middle = deduped[1:-1][-max(sample_frames - 2, 0) :]
            deduped = [deduped[0], *keep_middle, deduped[-1]]
        while len(deduped) < sample_frames:
            ratio = len(deduped) / max(sample_frames - 1, 1)
            candidate = timestamps[0] + ratio * (final_time - timestamps[0])
            if not any(abs(candidate - existing) < 0.05 for existing in deduped):
                deduped.insert(-1, candidate)
            else:
                break
        return sorted(deduped)

    @staticmethod
    def _frame_signal_values(frame: Any, path: str) -> Any:
        signals = getattr(frame, "signals", None)
        if isinstance(signals, Mapping) and path in signals:
            return signals[path]
        if path == "observation.state":
            return getattr(frame, "observation_state", None) or getattr(frame, "state", None)
        if path == "action":
            return getattr(frame, "action", None)
        return None

    def _gripper_rules(
        self, field_rules: FieldRuleProfile | None
    ) -> list[SignalRule]:
        if field_rules is None or field_rules.signals is None:
            return []
        rules: list[SignalRule] = []
        for rule in field_rules.signals:
            if (
                rule.semantics != "gripper"
                or not rule.indices
                or rule.closed_threshold is None
            ):
                continue
            rules.append(rule)
        return rules

    def _last_gripper_event_times(
        self,
        trajectory_frames: list[Any],
        field_rules: FieldRuleProfile | None = None,
    ) -> list[float]:
        event_times: list[float] = []
        for rule in self._gripper_rules(field_rules):
            assert rule.closed_threshold is not None
            for gripper_index in rule.indices or ():
                values: list[float] = []
                for frame in trajectory_frames:
                    source = self._frame_signal_values(frame, rule.path)
                    if source is None or len(source) <= gripper_index:
                        values = []
                        break
                    values.append(float(source[gripper_index]))
                if len(values) < 2:
                    continue
                event_index: int | None = None
                for index in range(1, len(values)):
                    was_closed = values[index - 1] >= rule.closed_threshold
                    is_closed = values[index] >= rule.closed_threshold
                    if was_closed != is_closed:
                        event_index = index
                if event_index is not None:
                    event_times.append(float(trajectory_frames[event_index].timestamp))
        return event_times

    def _keyframe_labels(self, count: int) -> list[str]:
        if count == 1:
            return ["final frame"]
        if count == 2:
            return ["start frame", "final frame"]
        if count == 3:
            return ["start frame", "last gripper event", "final frame"]
        return [
            "start frame",
            *[f"gripper event frame {index}" for index in range(1, count - 1)],
            "final frame",
        ]

    def _ffmpeg_path(self) -> str | None:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            return ffmpeg
        imageio_ffmpeg = _import_imageio_ffmpeg()
        if imageio_ffmpeg is None:
            return None
        return str(imageio_ffmpeg.get_ffmpeg_exe())

    def _prompt(self, settings: VlmSettings, task: str) -> str:
        prompt = settings.prompt.strip()
        if "{task}" in prompt:
            return prompt.replace("{task}", task)
        return (
            f"{prompt}\n\nTask description: {task}\n"
            "Judge whether the task was accomplished. Return JSON like "
            '{"success": true, "score": 1.0, "reason": "brief explanation"}.'
        )

    @staticmethod
    def _response_content_text(result: object) -> str:
        """Read the chat-completion message without crashing on malformed payloads."""
        if not isinstance(result, Mapping):
            raise VlmEvaluationError("VLM response is not a JSON object")
        choices = result.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], Mapping):
            raise VlmEvaluationError("VLM response has no usable choice")
        message = choices[0].get("message")
        if not isinstance(message, Mapping):
            raise VlmEvaluationError("VLM response has no usable message")
        text = message.get("content")
        if not isinstance(text, str) or not text.strip():
            raise VlmEvaluationError("VLM response has no usable content")
        return text

    def _parse_evaluation(
        self,
        text: str,
        *,
        raw_response: dict | None = None,
        token_usage: dict | None = None,
        image_count: int | None = None,
    ) -> VlmEvaluation:
        if not isinstance(text, str) or not text.strip():
            raise VlmEvaluationError("VLM returned empty content")
        try:
            parsed: object = json.loads(text)
        except json.JSONDecodeError:
            start = text.find("{")
            end = text.rfind("}")
            if start == -1 or end == -1 or end <= start:
                raise VlmEvaluationError(f"VLM returned non-JSON content: {text[:160]}")
            try:
                parsed = json.loads(text[start : end + 1])
            except json.JSONDecodeError as error:
                raise VlmEvaluationError(f"VLM returned non-JSON content: {text[:160]}") from error
        if not isinstance(parsed, Mapping):
            raise VlmEvaluationError("VLM response is not a JSON object")

        score_value = parsed.get("score")
        if isinstance(score_value, bool) or score_value is None:
            score = 1.0 if bool(parsed.get("success")) else 0.0
        elif isinstance(score_value, (int, float)) and math.isfinite(float(score_value)):
            score = max(0.0, min(1.0, float(score_value)))
        else:
            raise VlmEvaluationError("VLM returned an invalid score")
        success_value = parsed.get("success", score >= 0.5)
        if not isinstance(success_value, bool):
            raise VlmEvaluationError("VLM returned an invalid success flag")
        reason = str(parsed.get("reason", "")).strip()

        validated_usage = (
            normalize_token_usage(token_usage)
            if token_usage is not None
            else extract_token_usage(raw_response)
        )
        actual_images = (
            image_count
            if isinstance(image_count, int) and not isinstance(image_count, bool) and image_count >= 0
            else None
        )
        return VlmEvaluation(
            success=success_value,
            score=score,
            reason=reason,
            raw_response=raw_response,
            token_usage=validated_usage,
            image_count=actual_images,
        )
