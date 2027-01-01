/** Static riverfront illustration. Repeated windows and ripples share a fixed seed. */
function skyline(offset: number, color: string, scale: number) {
  return Array.from({ length: 38 }, (_, i) => {
    const x = i * 32 - 130 + offset;
    const height =
      (40 + ((i * 77 + offset) % 83) + 65 * Math.cos(x / 115) ** 2) * scale;
    const w = 29 + ((i * 19) % 18);
    return (
      <g
        key={i}
        transform={"translate(" + x + " " + (534 - height) + ")"}
        fill={color}
      >
        <rect width={w} height={height} />
        <rect x="5" width={w - 16} y="-6" height="8" />
        {i % 3 === 0 && <path d="M10 0v-26h1v26" />}
        <rect
          width={w - 8}
          x="4"
          y="5"
          height={height - 8}
          fill="url(#windows)"
        />
        <rect width={w / 4} height={height} opacity=".18" fill="#142538" />
      </g>
    );
  });
}
export default function City() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 880 900"
      preserveAspectRatio="xMidYMid slice"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#e97d44" />
          <stop offset=".33" stopColor="#ffbd5c" />
          <stop offset=".56" stopColor="#ffe09c" />
        </linearGradient>
        <linearGradient id="river" x2="0" y2="1">
          <stop stopColor="#f6aa54" />
          <stop offset=".26" stopColor="#b15b43" />
          <stop offset=".63" stopColor="#293349" />
          <stop offset="1" stopColor="#0c2033" />
        </linearGradient>
        <linearGradient id="shade" x2="0" y2="1">
          <stop stopColor="#0c2033" stopOpacity="0" />
          <stop offset="1" stopColor="#0c2033" />
        </linearGradient>
        <pattern
          id="windows"
          width="7"
          height="10"
          patternUnits="userSpaceOnUse"
        >
          <rect width="3" height="5" fill="#ffdb89" opacity=".37" />
        </pattern>
        <filter id="grain">
          <feTurbulence
            type="fractalNoise"
            baseFrequency=".72"
            numOctaves="3"
            stitchTiles="stitch"
          />
        </filter>
      </defs>
      <rect width="880" height="900" fill="url(#sky)" />
      {[238, 198, 163].map((r) => (
        <circle
          key={r}
          cx="468"
          cy="320"
          r={r}
          fill="none"
          stroke="#fff4b9"
          opacity=".38"
        />
      ))}
      <circle cx="468" cy="320" r="126" fill="#fff1b1" />
      <g fill="#fff0bc" opacity=".52">
        <path d="M-30 195l260-7 30 3 78 5zm560 74 170-8 21-5 200-4v12zM0 366l304-12 42 4 170 8zM550 148l182-5 121 5z" />
      </g>
      <g fill="none" stroke="#583936" strokeWidth="2.5" strokeLinecap="round">
        {[
          [294, 175, 1],
          [334, 149, 0.7],
          [367, 173, 0.55],
          [584, 238, 0.7],
          [620, 213, 0.55],
        ].map(([x, y, s]) => (
          <path
            key={x}
            transform={"translate(" + x + " " + y + ") scale(" + s + ")"}
            d="M-15-6Q-5-7 0 0Q4-10 16-11"
          />
        ))}
      </g>
      {skyline(7, "#e7984e", 0.83)}
      {skyline(22, "#bd6541", 0.66)}
      <path
        fill="#914538"
        d="M100 520V280l16-18v-32h2v30l22-14v274zm532 0V351h12v-37h34v37h11v169z"
      />
      {skyline(0, "#823e37", 0.48)}
      <rect y="534" width="880" height="366" fill="url(#river)" />
      {Array.from({ length: 170 }, (_, i) => (
        <rect
          key={i}
          x={(i * 143.7) % 881}
          y={536 + ((i * 71) % 267)}
          width={14 + (i % 65)}
          height={(i % 4) + 1}
          fill="#1e2a3c"
          opacity=".32"
        />
      ))}
      {Array.from({ length: 70 }, (_, i) => (
        <rect
          key={i}
          x={390 + 100 * Math.sin(33 * i)}
          y={536 + i * 2.6}
          width={40 + ((i * 47) % 123)}
          height={(i % 4) + 1}
          fill="#ffdc78"
          opacity={1 - i / 78}
        />
      ))}
      <g fill="#25273a">
        <path d="M0 446L880 433V449L0 464ZM0 505h160l60 44H0zM880 501H783l-48 42h145z" />
        {[232, 706].map((x) => (
          <g key={x} transform={"translate(" + x + " 0)"}>
            <path d="M-20 548l15-249H5l14 249zm-10 0v-11h60v11z" />
            {Array.from({ length: 11 }, (_, i) => (
              <path
                key={i}
                d={
                  "M0 " +
                  (300 + i * 10) +
                  "L" +
                  (219 - i * 17) +
                  " 444M0 " +
                  (300 + i * 10) +
                  "L-" +
                  (219 - i * 17) +
                  " 444"
                }
                stroke="#25273a"
                strokeWidth="1.5"
              />
            ))}
          </g>
        ))}
        <path d="M566 610q66 7 139-5l-21 18h-89zm23 1 6-19h64l15 19zm34-19v-18h3v18z" />
        <path d="M573 617h140l-28 3h-79l-16 4h102l-28 4h-61z" opacity=".58" />
      </g>
      <rect y="590" width="880" height="310" fill="url(#shade)" />
      <rect width="880" height="900" filter="url(#grain)" opacity=".1" />
    </svg>
  );
}
