"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { Float, Sphere, MeshDistortMaterial } from "@react-three/drei";
import { useRef } from "react";
import type { Mesh } from "three";

function Orbs() {
  const group = useRef<Mesh>(null);
  useFrame((_, delta) => {
    if (group.current) group.current.rotation.y += delta * 0.15;
  });
  const colors = ["#E8A33D", "#3F7D5E", "#C04A3A", "#E8A33D", "#3F7D5E"];
  return (
    <group ref={group}>
      {colors.map((color, i) => {
        const angle = (i / colors.length) * Math.PI * 2;
        const r = 1.6;
        return (
          <Float key={i} speed={1.2} rotationIntensity={0.4} floatIntensity={0.6}>
            <Sphere args={[0.28 + (i % 2) * 0.08, 32, 32]} position={[Math.cos(angle) * r, Math.sin(i) * 0.4, Math.sin(angle) * r]}>
              <MeshDistortMaterial color={color} roughness={0.3} metalness={0.1} distort={0.25} speed={1.5} />
            </Sphere>
          </Float>
        );
      })}
    </group>
  );
}

export function Scene3D() {
  return (
    <Canvas camera={{ position: [0, 0, 5], fov: 45 }} dpr={[1, 1.5]} gl={{ antialias: true, alpha: true }}>
      <ambientLight intensity={0.6} />
      <directionalLight position={[4, 4, 4]} intensity={0.8} />
      <Orbs />
    </Canvas>
  );
}
