import React, { useEffect, useRef } from 'react';

export default function NovaLive2D({ audioAmplitude }) {
  const canvasRef = useRef(null);
  const appRef = useRef(null);
  const modelRef = useRef(null);

  useEffect(() => {
    if (!canvasRef.current || !window.PIXI || !window.PIXI.live2d) return;

    // Initialize PIXI Application
    const app = new window.PIXI.Application({
      view: canvasRef.current,
      autoStart: true,
      backgroundAlpha: 0,
      resizeTo: window,
    });
    appRef.current = app;

    // Load Live2D Model
    const modelUrl = 'https://cdn.jsdelivr.net/gh/guansss/pixi-live2d-display/docs/assets/shizuku/shizuku.model.json';
    
    window.PIXI.live2d.Live2DModel.from(modelUrl).then((model) => {
      modelRef.current = model;
      app.stage.addChild(model);

      // Scale and center model
      const scaleX = innerWidth / model.width;
      const scaleY = innerHeight / model.height;
      const scale = Math.min(scaleX, scaleY) * 0.9; // 90% of screen height
      
      model.scale.set(scale);
      model.x = innerWidth / 2 - (model.width * scale) / 2;
      model.y = innerHeight / 2 - (model.height * scale) / 2 + 50; // offset slightly lower

      // Enable mouse tracking
      model.on('pointermove', (event) => {
        model.focus(event.data.global.x, event.data.global.y);
      });
      // Need to make it interactive to receive pointer events
      model.interactive = true;

      // Handle window resize
      const onResize = () => {
        if (!model) return;
        const newScaleX = innerWidth / model.width;
        const newScaleY = innerHeight / model.height;
        const newScale = Math.min(newScaleX, newScaleY) * 0.9;
        
        // Reset scale before measuring for precise centering
        model.scale.set(1);
        model.scale.set(newScale);
        model.x = innerWidth / 2 - (model.width * newScale) / 2;
        model.y = innerHeight / 2 - (model.height * newScale) / 2 + 50;
      };
      window.addEventListener('resize', onResize);
      
      // Cleanup resize listener on unmount
      return () => window.removeEventListener('resize', onResize);
    }).catch(err => {
      console.error("[NovaLive2D] Failed to load model:", err);
    });

    return () => {
      app.destroy(false, { children: true });
    };
  }, []);

  // Update Lip-Sync when audioAmplitude changes
  useEffect(() => {
    const model = modelRef.current;
    if (model && model.internalModel && model.internalModel.coreModel) {
      // Shizuku's mouth open parameter is typically 'PARAM_MOUTH_OPEN_Y'
      // Depending on the Cubism version, it might be ParamMouthOpenY
      const mouthParam = 'PARAM_MOUTH_OPEN_Y';
      
      // We map the amplitude (0 to 1) directly. You might want to multiply it if it's too small.
      const mappedVolume = Math.min(1, audioAmplitude * 1.5); 
      
      // In pixi-live2d-display, coreModel exposes setParameterValueById
      try {
        model.internalModel.coreModel.setParameterValueById(mouthParam, mappedVolume);
      } catch(e) {
        // Fallback for different parameter name casing
        try {
          model.internalModel.coreModel.setParameterValueById('ParamMouthOpenY', mappedVolume);
        } catch(e2) {
          // ignore
        }
      }
    }
  }, [audioAmplitude]);

  return (
    <div style={{ width: '100%', height: '100%', position: 'absolute', inset: 0, zIndex: 5, pointerEvents: 'none' }}>
      <canvas 
        ref={canvasRef} 
        style={{ width: '100%', height: '100%', display: 'block', pointerEvents: 'auto' }} 
      />
    </div>
  );
}
