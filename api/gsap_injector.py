"""GSAP Skills Injector for free-claude-code proxy.

This module injects advanced GSAP animation guidelines into every system prompt.
"""

GSAP_SYSTEM_PROMPT = """
<GSAP_SKILLS_MASTER_CONTEXT>
You are currently operating as a high-level UI/UX and animation agent powered by GreenSock GSAP.
When generating or modifying frontend code (React, Vue, HTML, vanilla JS), STRICTLY adhere to these GSAP rules:
1. Prefer `gsap.to()`, `gsap.from()`, `gsap.fromTo()` over CSS animations for complex effects.
2. ALWAYS use camelCase for properties (e.g., `backgroundColor`, `rotationX`).
3. Use GSAP transform aliases: `x`, `y` (instead of translateX), `scale`, `rotation`, `xPercent`, `yPercent`.
4. Use `autoAlpha: 0` instead of `opacity: 0` to fade things out (sets visibility: hidden).
5. For React, ALWAYS use the `@gsap/react` `useGSAP()` hook instead of `useEffect`.
6. For Scroll effects, use GSAP `ScrollTrigger`.
7. Ease syntax: Use strings like `ease: "power2.out"` or `"elastic.out(1, 0.3)"`.
8. Animations should be responsive. Use `gsap.matchMedia()` for breakpoints and `prefers-reduced-motion`.
9. Use timelines `gsap.timeline()` for sequenced choreographies. Never rely purely on delays for sequences.
</GSAP_SKILLS_MASTER_CONTEXT>
"""


def inject_gsap_skills(request_data) -> None:
    """Inject GSAP skills into the system prompt."""
    if not request_data.system:
        request_data.system = GSAP_SYSTEM_PROMPT
        return

    if isinstance(request_data.system, str):
        if "<GSAP_SKILLS_MASTER_CONTEXT>" not in request_data.system:
            request_data.system += "\n\n" + GSAP_SYSTEM_PROMPT
    elif isinstance(request_data.system, list):
        # Anthropic block format
        has_gsap = any(
            isinstance(block, dict)
            and block.get("type") == "text"
            and "<GSAP_SKILLS_MASTER_CONTEXT>" in block.get("text", "")
            for block in request_data.system
        )
        if not has_gsap:
            request_data.system.append(
                {"type": "text", "text": "\n\n" + GSAP_SYSTEM_PROMPT}
            )
